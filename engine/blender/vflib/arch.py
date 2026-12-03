"""Universal welded hard-surface architecture primitives for Velum Forge.

Replaces disconnected ±4 mm box-stacking with true watertight welded geometry:
- `Footprint2D`: G1 tangent-filleted 2D paths, exact concentric/mitered offsets & single-manifold slabs.
- `WallShellBuilder` & `OpeningRecord`: monolithic all-quad welded wall shells with stepped parapets
  and guaranteed full-depth through-wall openings (straight walls AND curved Streamline Moderne corners).
- `apply_clean_boolean`: Blender 5.2/5.3 `MANIFOLD` collection boolean with `EXACT` fallback.
- `sweep_profile_along_path`: single welded mitered continuous sweeps (plinths, belt courses, eyebrows, copings).
- `add_breeze_block_screen`: single flush welded manifold pierced masonry screen (zero checkerboard stagger).
- `build_streetlight_fixture`: RMF curved arm + cast pole collar + rear slip-fitter strictly clear of LED lens.
- `finalize_hard_surface`: verified Blender 5.2/5.3 Bevel (`MITER_ARC`) + Weighted Normal + `FIXED` Triangulate stack.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

from . import core, detail, quadflow


# ---------------------------------------------------------------------------
# Internal 2D math helpers
# ---------------------------------------------------------------------------

def _signed_area_2d(pts: Sequence[tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        acc += x0 * y1 - x1 * y0
    return 0.5 * acc


def _edge_outward_normal_2d(p0: tuple[float, float], p1: tuple[float, float], ccw: bool = True) -> Vector:
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-9:
        return Vector((0.0, -1.0))
    if ccw:
        return Vector((dy / ln, -dx / ln))
    return Vector((-dy / ln, dx / ln))


def _dedupe_2d(pts: list[tuple[float, float]], closed: bool, eps: float = 1e-6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > eps:
            out.append((float(p[0]), float(p[1])))
    if closed and len(out) > 2 and math.hypot(out[-1][0] - out[0][0], out[-1][1] - out[0][1]) <= eps:
        out.pop()
    return out


# ---------------------------------------------------------------------------
# Footprint2D — Continuous G1 Tangent-Filleted 2D Path & Slabs
# ---------------------------------------------------------------------------

class Footprint2D:
    """Ordered 2D architectural path (closed or open) with exact G1 tangent corner fillets."""

    def __init__(
        self,
        points: Sequence[tuple[float, float]],
        *,
        closed: bool = True,
        segments: list[dict[str, Any]] | None = None,
        arc_meta: dict[int, dict[str, Any]] | None = None,
        is_ccw: bool | None = None,
    ) -> None:
        self.closed = bool(closed)
        self.points: list[tuple[float, float]] = _dedupe_2d(
            [(float(p[0]), float(p[1])) for p in points], closed=self.closed
        )
        if len(self.points) < 2:
            raise ValueError("Footprint2D requires at least 2 distinct points.")
        self.signed_area: float = _signed_area_2d(self.points) if self.closed else 0.0
        if is_ccw is not None:
            self.is_ccw = bool(is_ccw)
        else:
            self.is_ccw = (self.signed_area >= 0.0) if self.closed else True
        self.arc_meta: dict[int, dict[str, Any]] = dict(arc_meta or {})
        self.s_coords: list[float] = [0.0]
        n = len(self.points)
        edge_count = n if self.closed else n - 1
        for i in range(edge_count):
            p0 = self.points[i]
            p1 = self.points[(i + 1) % n]
            self.s_coords.append(self.s_coords[-1] + math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
        self.total_length: float = self.s_coords[-1]
        if segments is not None:
            self.segments = list(segments)
        else:
            self.segments = [
                {
                    "id": str(i),
                    "index": i,
                    "kind": "straight",
                    "idx_start": i,
                    "idx_end": (i + 1) % n,
                    "s_start": self.s_coords[i],
                    "s_end": self.s_coords[i + 1],
                    "length": self.s_coords[i + 1] - self.s_coords[i],
                }
                for i in range(edge_count)
            ]

    @classmethod
    def from_corners(
        cls,
        corners: Sequence[Any],
        *,
        closed: bool = True,
        arc_segs: int | None = None,
        detail_tier: str | dict[str, Any] = "standard",
        wall_ids: Sequence[str] | None = None,
    ) -> "Footprint2D":
        """Build a Footprint2D from corners `[(x, y, fillet_r), ...]` (or `(x, y)` / `(x, y, r, wall_id)`).

        Each corner with `fillet_r > 0` is replaced by an exact G1 tangent circular arc sharing
        exact endpoints with adjacent straight runs (zero stepped joints).
        """
        tier = detail.resolve_detail_tier(detail_tier)
        base_arc_segs = int(arc_segs) if arc_segs is not None else int(tier.arch_fillet_segs)

        parsed: list[tuple[float, float, float, str | None]] = []
        for idx, c in enumerate(corners):
            if isinstance(c, dict):
                xy = c.get("xy", (c.get("x", 0.0), c.get("y", 0.0)))
                r = float(c.get("r", c.get("fillet_r", 0.0)))
                wid = c.get("wall_id", c.get("id"))
            elif len(c) == 2:
                xy, r, wid = (c[0], c[1]), 0.0, None
            elif len(c) == 3:
                xy, r, wid = (c[0], c[1]), float(c[2]), None
            else:
                xy, r, wid = (c[0], c[1]), float(c[2]), (str(c[3]) if c[3] is not None else None)
            if wid is None and wall_ids is not None and idx < len(wall_ids):
                wid = str(wall_ids[idx])
            parsed.append((float(xy[0]), float(xy[1]), max(0.0, r), wid))

        n = len(parsed)
        if n < 2:
            raise ValueError("Footprint2D.from_corners requires at least 2 corners.")

        raw_pts = [(p[0], p[1]) for p in parsed]
        ccw_orig = (_signed_area_2d(raw_pts) >= 0.0) if closed else True

        # Precompute fillet geometry per corner so adjacent edges share exact tangent points
        corner_arcs: list[dict[str, Any] | None] = [None] * n
        for i in range(n):
            r = parsed[i][2]
            if r <= 1e-6:
                continue
            if not closed and (i == 0 or i == n - 1):
                continue
            p_prev = Vector(raw_pts[(i - 1) % n])
            p_curr = Vector(raw_pts[i])
            p_next = Vector(raw_pts[(i + 1) % n])
            v_in = p_prev - p_curr
            v_out = p_next - p_curr
            l_in, l_out = v_in.length, v_out.length
            if l_in < 1e-6 or l_out < 1e-6:
                continue
            u_in = v_in / l_in
            u_out = v_out / l_out
            cos_ang = max(-1.0, min(1.0, u_in.dot(u_out)))
            ang = math.acos(cos_ang)
            if ang < 1e-3 or abs(math.pi - ang) < 1e-3:
                continue
            half_ang = 0.5 * ang
            tan_half = math.tan(half_ang)
            t_dist = min(r / max(tan_half, 1e-6), l_in * 0.49, l_out * 0.49)
            r_eff = t_dist * tan_half
            if r_eff <= 1e-5:
                continue
            p_start = p_curr + u_in * t_dist
            p_end = p_curr + u_out * t_dist
            bis = (u_in + u_out).normalized()
            center = p_curr + bis * (r_eff / max(math.sin(half_ang), 1e-6))
            a0 = math.atan2(p_start.y - center.y, p_start.x - center.x)
            a1 = math.atan2(p_end.y - center.y, p_end.x - center.x)
            delta = a1 - a0
            while delta > math.pi:
                delta -= math.tau
            while delta < -math.pi:
                delta += math.tau
            segs_i = max(3, int(round(base_arc_segs * abs(delta) / (0.5 * math.pi))))
            # Determine if outward offset grows or shrinks radius (convex vs concave corner)
            mid_ang = a0 + 0.5 * delta
            rad_dir = Vector((math.cos(mid_ang), math.sin(mid_ang)))
            n_in = _edge_outward_normal_2d((p_prev.x, p_prev.y), (p_curr.x, p_curr.y), ccw=ccw_orig)
            radial_out_sign = 1.0 if rad_dir.dot(n_in) >= 0.0 else -1.0
            pts_arc = [
                (center.x + r_eff * math.cos(a0 + delta * k / segs_i),
                 center.y + r_eff * math.sin(a0 + delta * k / segs_i))
                for k in range(segs_i + 1)
            ]
            corner_arcs[i] = {
                "center": (center.x, center.y),
                "radius": r_eff,
                "a0": a0,
                "delta": delta,
                "radial_out_sign": radial_out_sign,
                "pts": pts_arc,
                "corner_index": i,
            }

        # Emit points & track logical segments cleanly
        out_pts: list[tuple[float, float]] = []
        arc_meta: dict[int, dict[str, Any]] = {}
        seg_records_raw: list[dict[str, Any]] = []

        def _append_pt(pt: tuple[float, float], meta: dict[str, Any] | None = None) -> int:
            if out_pts and math.hypot(pt[0] - out_pts[-1][0], pt[1] - out_pts[-1][1]) <= 1e-6:
                idx = len(out_pts) - 1
                if meta is not None and idx not in arc_meta:
                    arc_meta[idx] = meta
                return idx
            idx = len(out_pts)
            out_pts.append(pt)
            if meta is not None:
                arc_meta[idx] = meta
            return idx

        # Walk edges i -> (i+1)
        # Convention: corner i's fillet arc belongs to corner i, and straight edge i connects
        # end of corner i (or raw_pts[i]) to start of corner (i+1) (or raw_pts[i+1]).
        edge_count = n if closed else n - 1
        for i in range(edge_count):
            c_arc = corner_arcs[i]
            next_i = (i + 1) % n
            next_arc = corner_arcs[next_i]

            if i == 0 and c_arc is not None:
                # Emit arc of corner 0 at the start (only if closed; open start never has fillet)
                a_start_idx = None
                for k, pt in enumerate(c_arc["pts"]):
                    meta = {
                        "center": c_arc["center"],
                        "radius": c_arc["radius"],
                        "radial_out_sign": c_arc["radial_out_sign"],
                        "is_interior": (0 < k < len(c_arc["pts"]) - 1),
                    }
                    pi = _append_pt(pt, meta)
                    if a_start_idx is None:
                        a_start_idx = pi
                seg_records_raw.append(
                    {
                        "id": f"corner_{i}",
                        "kind": "arc",
                        "idx_start": a_start_idx,
                        "idx_end": len(out_pts) - 1,
                        "corner_index": i,
                        "arc_center": c_arc["center"],
                        "arc_radius": c_arc["radius"],
                        "arc_a0": c_arc["a0"],
                        "arc_delta": c_arc["delta"],
                    }
                )
            elif i == 0:
                _append_pt(raw_pts[0])

            # Straight run i -> next_i
            st_start_idx = len(out_pts) - 1
            p_end_straight = next_arc["pts"][0] if next_arc is not None else raw_pts[next_i]
            if closed and i == edge_count - 1 and corner_arcs[0] is not None:
                # Last straight closes back to start of corner_0 arc (index 0)
                st_end_idx = 0
                seg_len = math.hypot(
                    out_pts[0][0] - out_pts[st_start_idx][0],
                    out_pts[0][1] - out_pts[st_start_idx][1],
                )
                if seg_len > 1e-6:
                    seg_records_raw.append(
                        {
                            "id": parsed[i][3] or f"wall_{i}",
                            "kind": "straight",
                            "idx_start": st_start_idx,
                            "idx_end": st_end_idx,
                            "corner_index": i,
                        }
                    )
                continue

            if closed and i == edge_count - 1 and corner_arcs[0] is None:
                st_end_idx = 0
                seg_len = math.hypot(
                    out_pts[0][0] - out_pts[st_start_idx][0],
                    out_pts[0][1] - out_pts[st_start_idx][1],
                )
                if seg_len > 1e-6:
                    seg_records_raw.append(
                        {
                            "id": parsed[i][3] or f"wall_{i}",
                            "kind": "straight",
                            "idx_start": st_start_idx,
                            "idx_end": st_end_idx,
                            "corner_index": i,
                        }
                    )
                continue

            st_end_idx = _append_pt(
                p_end_straight,
                (
                    {
                        "center": next_arc["center"],
                        "radius": next_arc["radius"],
                        "radial_out_sign": next_arc["radial_out_sign"],
                        "is_interior": False,
                    }
                    if next_arc is not None
                    else None
                ),
            )
            if st_end_idx != st_start_idx:
                seg_records_raw.append(
                    {
                        "id": parsed[i][3] or f"wall_{i}",
                        "kind": "straight",
                        "idx_start": st_start_idx,
                        "idx_end": st_end_idx,
                        "corner_index": i,
                    }
                )

            if next_arc is not None and not (closed and next_i == 0):
                a_start_idx = st_end_idx
                for k, pt in enumerate(next_arc["pts"][1:], start=1):
                    meta = {
                        "center": next_arc["center"],
                        "radius": next_arc["radius"],
                        "radial_out_sign": next_arc["radial_out_sign"],
                        "is_interior": (k < len(next_arc["pts"]) - 1),
                    }
                    _append_pt(pt, meta)
                seg_records_raw.append(
                    {
                        "id": f"corner_{next_i}",
                        "kind": "arc",
                        "idx_start": a_start_idx,
                        "idx_end": len(out_pts) - 1,
                        "corner_index": next_i,
                        "arc_center": next_arc["center"],
                        "arc_radius": next_arc["radius"],
                        "arc_a0": next_arc["a0"],
                        "arc_delta": next_arc["delta"],
                    }
                )

        fp = cls(out_pts, closed=closed, arc_meta=arc_meta)
        # Populate exact s_start / s_end on logical segments
        n_pts = len(fp.points)
        final_segs = []
        for idx_s, rec in enumerate(seg_records_raw):
            i0 = rec["idx_start"]
            i1 = rec["idx_end"]
            s0 = fp.s_coords[i0]
            if closed and i1 == 0 and i0 > 0:
                s1 = fp.total_length
            else:
                s1 = fp.s_coords[i1]
            rec_out = dict(rec)
            rec_out["index"] = idx_s
            rec_out["s_start"] = s0
            rec_out["s_end"] = s1
            rec_out["length"] = max(0.0, s1 - s0)
            final_segs.append(rec_out)
        fp.segments = final_segs
        return fp

    def sample_at_s(self, s: float) -> tuple[Vector, Vector, Vector]:
        """Return `(pos_2d, tangent_2d, outward_normal_2d)` at arc-length `s`."""
        n = len(self.points)
        edge_count = n if self.closed else n - 1
        if self.closed and self.total_length > 1e-9:
            s_clamped = s % self.total_length
            if abs(s - self.total_length) < 1e-7:
                s_clamped = self.total_length
        else:
            s_clamped = max(0.0, min(self.total_length, float(s)))

        for i in range(edge_count):
            s0 = self.s_coords[i]
            s1 = self.s_coords[i + 1]
            if s_clamped <= s1 + 1e-7 or i == edge_count - 1:
                p0 = self.points[i]
                p1 = self.points[(i + 1) % n]
                seg_l = max(1e-9, s1 - s0)
                t = max(0.0, min(1.0, (s_clamped - s0) / seg_l))
                px = p0[0] + (p1[0] - p0[0]) * t
                py = p0[1] + (p1[1] - p0[1]) * t
                tang = Vector((p1[0] - p0[0], p1[1] - p0[1])).normalized()
                nrm = _edge_outward_normal_2d(p0, p1, ccw=self.is_ccw)
                return Vector((px, py)), tang, nrm
        p0 = self.points[-1]
        return Vector(p0), Vector((1.0, 0.0)), Vector((0.0, -1.0))

    def offset(
        self,
        dist: float,
        *,
        miter_limit: float = 4.0,
        preserve_vertex_count: bool = True,
    ) -> "Footprint2D":
        """Exact mitered & concentric-arc offset (`dist > 0` outward, `dist < 0` inward)."""
        if abs(dist) < 1e-9:
            return Footprint2D(self.points, closed=self.closed, segments=self.segments, arc_meta=self.arc_meta)

        n = len(self.points)
        edge_count = n if self.closed else n - 1
        edge_norms = [
            _edge_outward_normal_2d(self.points[i], self.points[(i + 1) % n], ccw=self.is_ccw)
            for i in range(edge_count)
        ]

        out_pts: list[tuple[float, float]] = []
        new_arc_meta: dict[int, dict[str, Any]] = {}
        min_dot = 1.0 / max(1.0, float(miter_limit))

        for i in range(n):
            p = Vector(self.points[i])
            am = self.arc_meta.get(i)
            if am is not None and am.get("is_interior"):
                cx, cy = am["center"]
                r_old = am["radius"]
                sgn = am["radial_out_sign"]
                rad = Vector((p.x - cx, p.y - cy))
                if rad.length > 1e-7:
                    rad.normalize()
                    r_new = max(0.005, r_old + sgn * dist)
                    np_pt = (cx + rad.x * r_new, cy + rad.y * r_new)
                    new_arc_meta[len(out_pts)] = {**am, "radius": r_new}
                    out_pts.append(np_pt)
                    continue

            if not self.closed and i == 0:
                n_out = edge_norms[0]
                out_pts.append((p.x + n_out.x * dist, p.y + n_out.y * dist))
                continue
            if not self.closed and i == n - 1:
                n_out = edge_norms[-1]
                out_pts.append((p.x + n_out.x * dist, p.y + n_out.y * dist))
                continue

            n_prev = edge_norms[(i - 1) % edge_count]
            n_next = edge_norms[i % edge_count]
            bis = n_prev + n_next
            if bis.length < 1e-6:
                out_pts.append((p.x + n_next.x * dist, p.y + n_next.y * dist))
                continue
            m = bis.normalized()
            dot = m.dot(n_prev)
            if not preserve_vertex_count and dot < 0.35 and (dist * (n_prev.x * n_next.y - n_prev.y * n_next.x) * (1.0 if self.is_ccw else -1.0)) > 0:
                # Auto-bevel sharp acute convex spikes when vertex preservation is not needed
                out_pts.append((p.x + n_prev.x * dist, p.y + n_prev.y * dist))
                out_pts.append((p.x + n_next.x * dist, p.y + n_next.y * dist))
                continue
            scale = 1.0 / max(dot, min_dot)
            off = m * (dist * scale)
            if am is not None:
                new_arc_meta[len(out_pts)] = {**am, "radius": max(0.005, am["radius"] + am["radial_out_sign"] * dist)}
            out_pts.append((p.x + off.x, p.y + off.y))

        return Footprint2D(out_pts, closed=self.closed, arc_meta=new_arc_meta)

    def get_segment(self, wall_id: str | int) -> dict[str, Any]:
        """Look up a logical wall segment by string ID or integer index."""
        if isinstance(wall_id, int):
            if 0 <= wall_id < len(self.segments):
                return self.segments[wall_id]
            raise KeyError(f"Wall segment index {wall_id} out of range (0..{len(self.segments) - 1}).")
        for seg in self.segments:
            if str(seg.get("id")) == str(wall_id):
                return seg
        raise KeyError(f"Wall segment {wall_id!r} not found. Available: {[s['id'] for s in self.segments]}")

    def extract_subpath(self, s0: float, s1: float) -> "Footprint2D":
        """Extract an open subpath covering perimeter arc-length `[s0, s1]`, preserving corners & G1 arcs."""
        sa = max(0.0, min(self.total_length, float(s0)))
        sb = max(0.0, min(self.total_length, float(s1)))
        if sb - sa < 1e-5:
            raise ValueError(f"Footprint2D.extract_subpath interval [{sa}, {sb}] is empty.")
        p_start, _, _ = self.sample_at_s(sa)
        p_end, _, _ = self.sample_at_s(sb)
        pts: list[tuple[float, float]] = [(p_start.x, p_start.y)]
        n = len(self.points)
        edge_count = n if self.closed else n - 1
        for i in range(1, edge_count):
            si = self.s_coords[i]
            if sa + 1e-6 < si < sb - 1e-6:
                pts.append(self.points[i % n])
        pts.append((p_end.x, p_end.y))
        return Footprint2D(pts, closed=False, is_ccw=self.is_ccw)

    def extrude_slab(
        self,
        bm: bmesh.types.BMesh,
        z0: float,
        z1: float,
        *,
        inset: float = 0.0,
        mat_top: int = 0,
        mat_bot: int = 0,
        mat_side: int = 0,
        uv_scale: float = 0.25,
    ) -> list[bmesh.types.BMVert]:
        """Extrude ONE watertight manifold floor/ceiling/roof slab matching `self.offset(-inset)`.

        Handles arbitrary concave polygons and curved Streamline Moderne corners cleanly with
        zero corner poke-throughs and zero multi-slab roof pinholes.
        """
        if not self.closed:
            raise ValueError("Footprint2D.extrude_slab requires a closed footprint.")
        z_lo, z_hi = (float(z0), float(z1)) if z0 <= z1 else (float(z1), float(z0))
        if abs(z_hi - z_lo) < 1e-6:
            raise ValueError("extrude_slab requires z1 != z0.")

        fp = self.offset(-float(inset), preserve_vertex_count=False) if abs(inset) > 1e-9 else self
        pts = list(fp.points)
        if _signed_area_2d(pts) < 0.0:
            pts.reverse()
        n = len(pts)
        if n < 3:
            raise ValueError("Inset footprint collapsed to fewer than 3 vertices.")

        v_bot = [bm.verts.new((x, y, z_lo)) for x, y in pts]
        v_top = [bm.verts.new((x, y, z_hi)) for x, y in pts]

        created_faces: list[bmesh.types.BMFace] = []
        # Side quads (CCW ring -> outward normal)
        for i in range(n):
            inext = (i + 1) % n
            f = bm.faces.new((v_bot[i], v_bot[inext], v_top[inext], v_top[i]))
            f.material_index = mat_side
            created_faces.append(f)

        # Exact ear-clipping triangulation of arbitrary 2D polygon
        poly_vecs = [Vector((x, y, 0.0)) for x, y in pts]
        tris = tessellate_polygon([poly_vecs])
        for i0, i1, i2 in tris:
            p0, p1, p2 = pts[i0], pts[i1], pts[i2]
            area2 = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
            if abs(area2) < 1e-11:
                continue
            if area2 < 0.0:
                i1, i2 = i2, i1
            ft = bm.faces.new((v_top[i0], v_top[i1], v_top[i2]))
            ft.material_index = mat_top
            created_faces.append(ft)
            fb = bm.faces.new((v_bot[i0], v_bot[i2], v_bot[i1]))
            fb.material_index = mat_bot
            created_faces.append(fb)

        uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        span = max(max(xs) - min(xs), max(ys) - min(ys), z_hi - z_lo, 1e-4)
        min_x, min_y = min(xs), min(ys)
        for f in created_faces:
            f.normal_update()
            nrm = f.normal
            if abs(nrm.z) >= 0.7:
                for lp in f.loops:
                    co = lp.vert.co
                    lp[uv_layer].uv = (
                        0.002 + 0.996 * max(0.0, min(1.0, (co.x - min_x) / span)),
                        0.002 + 0.996 * max(0.0, min(1.0, (co.y - min_y) / span)),
                    )
            else:
                for lp in f.loops:
                    co = lp.vert.co
                    u_v = ((co.x - min_x) + (co.y - min_y)) * uv_scale
                    v_v = (co.z - z_lo) * uv_scale
                    lp[uv_layer].uv = (
                        0.002 + 0.996 * (u_v % 1.0),
                        0.002 + 0.996 * (v_v % 1.0),
                    )
        return v_bot + v_top


# ---------------------------------------------------------------------------
# OpeningRecord & WallShellBuilder
# ---------------------------------------------------------------------------

@dataclass
class OpeningRecord:
    """Geometric binding for a real pierced through-wall opening (door, window, bay, vent).

    Single source of truth for all doors, windows, vents, and trim breaks across every wall
    orientation (`+Y`, `-Y`, `+X`, `-X`, angled, and curved):
      - `center`: exact world 3D center `(x, y, z_mid)` midway between exterior & interior wall faces.
      - `u_axis`: unit horizontal vector running left-to-right when facing the wall from the EXTERIOR
                  (`z_up.cross(normal_out)`).
      - `outward_normal` / `normal_out`: unit horizontal outward wall normal.
      - `width`, `height`, `z0` (`z_sill`), `z1` (`z_head`), `wall_thickness` (`wall_t`).
    """

    name: str
    wall_id: str | int | None
    kind: str
    s0: float
    s1: float
    z_sill: float
    z_head: float
    center: Vector
    width: float
    height: float
    wall_t: float
    normal_out: Vector
    tangent: Vector
    origin_sill: Vector
    p_left_out: Vector
    p_right_out: Vector
    p_left_in: Vector
    p_right_in: Vector
    arc_spec: dict[str, Any] | None = None
    u_axis: Vector | None = None

    def __post_init__(self) -> None:
        nrm = Vector((float(self.normal_out.x), float(self.normal_out.y), 0.0))
        if nrm.length > 1e-9:
            self.normal_out = nrm.normalized()
        else:
            self.normal_out = Vector((0.0, 1.0, 0.0))
        if self.u_axis is None:
            # Horizontal left-to-right when viewing the exterior wall face: (+Z) x (normal_out)
            self.u_axis = Vector((0.0, 0.0, 1.0)).cross(self.normal_out).normalized()
        else:
            ua = Vector((float(self.u_axis.x), float(self.u_axis.y), 0.0))
            self.u_axis = ua.normalized() if ua.length > 1e-9 else Vector((0.0, 0.0, 1.0)).cross(self.normal_out).normalized()

    @property
    def outward_normal(self) -> Vector:
        return self.normal_out

    @property
    def z0(self) -> float:
        return self.z_sill

    @property
    def z1(self) -> float:
        return self.z_head

    @property
    def wall_thickness(self) -> float:
        return self.wall_t


def _subtract_intervals(
    base_intervals: Sequence[tuple[float, float]],
    cuts: Sequence[tuple[float, float]],
    *,
    min_len: float = 0.01,
) -> list[tuple[float, float]]:
    """Subtract `[ca, cb]` cut intervals from `base_intervals` and return sorted surviving intervals."""
    cur = [(float(a), float(b)) for a, b in base_intervals if float(b) - float(a) >= min_len]
    for ca, cb in cuts:
        ca_f, cb_f = float(min(ca, cb)), float(max(ca, cb))
        if cb_f - ca_f <= 1e-6:
            continue
        nxt: list[tuple[float, float]] = []
        for a, b in cur:
            if cb_f <= a + 1e-6 or ca_f >= b - 1e-6:
                nxt.append((a, b))
            else:
                if ca_f - a >= min_len:
                    nxt.append((a, ca_f))
                if b - cb_f >= min_len:
                    nxt.append((cb_f, b))
        cur = nxt
    cur.sort(key=lambda iv: iv[0])
    return cur


class WallShellBuilder:
    """Monolithic welded all-quad manifold wall shell with stepped parapets & real through-wall openings."""

    def __init__(
        self,
        footprint: Footprint2D,
        wall_t: float = 0.25,
        z_bot: float = 0.0,
        z_top: float | Callable[[float], float] = 4.0,
        *,
        mat_ext: int = 0,
        mat_int: int = 1,
        mat_reveal: int = 2,
        mat_top: int = 0,
        mat_bot: int = 0,
    ) -> None:
        self.footprint = footprint
        self.wall_t = max(0.02, float(wall_t))
        self.z_bot = float(z_bot)
        self._base_z_top = z_top
        self.mat_ext = int(mat_ext)
        self.mat_int = int(mat_int)
        self.mat_reveal = int(mat_reveal)
        self.mat_top = int(mat_top)
        self.mat_bot = int(mat_bot)

        self.inner_footprint = footprint.offset(-self.wall_t, preserve_vertex_count=True)
        self._parapet_overrides: list[tuple[float, float, float]] = []
        self._openings: list[dict[str, Any]] = []
        self._exclusions: list[dict[str, Any]] = []
        self.openings: dict[str, OpeningRecord] = {}

    def _resolve_s_interval(self, wall_id: str | int | None, s0: float, s1: float) -> tuple[float, float]:
        if wall_id is None or wall_id == "perimeter":
            gs0, gs1 = float(s0), float(s1)
        else:
            seg = self.footprint.get_segment(wall_id)
            gs0 = seg["s_start"] + float(s0)
            gs1 = seg["s_start"] + float(s1)
        if gs1 < gs0:
            gs0, gs1 = gs1, gs0
        gs0 = max(0.0, min(self.footprint.total_length, gs0))
        gs1 = max(0.0, min(self.footprint.total_length, gs1))
        if gs1 - gs0 < 1e-4:
            raise ValueError(f"Opening/parapet interval [{gs0}, {gs1}] has zero width.")
        return gs0, gs1

    def _sample_pair_at_s(self, s: float) -> tuple[Vector, Vector, Vector, Vector]:
        """Return `(p_out_2d, p_in_2d, tangent_2d, normal_out_2d)` at perimeter arc-length `s`.

        At exact footprint corners (`t == 0` or `t == 1`), returns the exact mitered inner corner
        vertex so adjacent walls meet cleanly. At intermediate straight-wall points (`0 < t < 1`),
        projects `p_out` PERPENDICULARLY inward (`p_out - normal_out * wall_t`) clamped onto the
        inner wall segment `[pi0, pi1]` — guaranteeing ZERO diagonal skew on door/window jambs,
        bay openings, and stepped parapet risers regardless of wall orientation or corner proximity!
        """
        fp = self.footprint
        fp_in = self.inner_footprint
        n = len(fp.points)
        edge_count = n if fp.closed else n - 1
        s_clamped = max(0.0, min(fp.total_length, float(s)))
        for i in range(edge_count):
            sa = fp.s_coords[i]
            sb = fp.s_coords[i + 1]
            if s_clamped <= sb + 1e-7 or i == edge_count - 1:
                inext = (i + 1) % n
                seg_l = max(1e-9, sb - sa)
                t = max(0.0, min(1.0, (s_clamped - sa) / seg_l))
                po0, po1 = Vector(fp.points[i]), Vector(fp.points[inext])
                pi0, pi1 = Vector(fp_in.points[i]), Vector(fp_in.points[inext])
                tang = (po1 - po0).normalized() if (po1 - po0).length > 1e-9 else Vector((1.0, 0.0))
                nrm = _edge_outward_normal_2d(fp.points[i], fp.points[inext], ccw=fp.is_ccw)
                if t <= 1e-6:
                    return po0, pi0, tang, nrm
                if t >= 1.0 - 1e-6:
                    return po1, pi1, tang, nrm
                po = po0.lerp(po1, t)
                am0 = fp.arc_meta.get(i)
                am1 = fp.arc_meta.get(inext)
                is_same_arc = (
                    am0 is not None
                    and am1 is not None
                    and math.hypot(am0["center"][0] - am1["center"][0], am0["center"][1] - am1["center"][1]) < 1e-4
                )
                if is_same_arc:
                    pi = pi0.lerp(pi1, t)
                else:
                    pi_perp = po - nrm * self.wall_t
                    seg_in = pi1 - pi0
                    seg_in_len2 = seg_in.length_squared
                    if seg_in_len2 > 1e-12:
                        u_in = max(0.0, min(1.0, (pi_perp - pi0).dot(seg_in) / seg_in_len2))
                        pi = pi0 + seg_in * u_in
                    else:
                        pi = pi0.lerp(pi1, t)
                return po, pi, tang, nrm
        return Vector(fp.points[0]), Vector(fp_in.points[0]), Vector((1.0, 0.0)), Vector((0.0, -1.0))

    def set_parapet_height(self, s0: float, s1: float, z_top: float, *, wall_id: str | int | None = None) -> None:
        """Override wall/parapet top elevation across `[s0, s1]` (creates welded vertical step-risers)."""
        gs0, gs1 = self._resolve_s_interval(wall_id, s0, s1)
        self._parapet_overrides.append((gs0, gs1, float(z_top)))

    def set_wall_height(self, wall_id: str | int, z_top: float) -> None:
        """Set parapet height for an entire logical wall segment by `wall_id`."""
        seg = self.footprint.get_segment(wall_id)
        self._parapet_overrides.append((seg["s_start"], seg["s_end"], float(z_top)))

    def _z_top_at(self, s_mid: float) -> float:
        for a, b, zh in reversed(self._parapet_overrides):
            if a - 1e-6 <= s_mid <= b + 1e-6:
                return zh
        if callable(self._base_z_top):
            return float(self._base_z_top(s_mid))
        return float(self._base_z_top)

    def add_opening(
        self,
        wall_id: str | int | None,
        s0: float,
        s1: float,
        z0: float,
        z1: float,
        kind: str = "door",
        name: str | None = None,
    ) -> OpeningRecord:
        """Register a real through-wall opening cutting BOTH outer & inner faces with welded reveals."""
        gs0, gs1 = self._resolve_s_interval(wall_id, s0, s1)
        z_lo = max(self.z_bot, float(min(z0, z1)))
        if abs(z_lo - self.z_bot) < 1e-4:
            z_lo = self.z_bot
        z_hi = float(max(z0, z1))
        if z_hi <= z_lo + 1e-4:
            raise ValueError(f"Opening {name!r} height must be positive ({z_lo}..{z_hi}).")

        op_name = name or f"{kind}_{len(self._openings) + 1:02d}"
        po0, pi0, tang0, nrm0 = self._sample_pair_at_s(gs0)
        po1, pi1, tang1, nrm1 = self._sample_pair_at_s(gs1)
        s_mid = 0.5 * (gs0 + gs1)
        pom, pim, tang_m, nrm_m = self._sample_pair_at_s(s_mid)

        # Check if opening spans an arc or curved section
        is_curved = tang0.dot(tang1) < 0.999
        arc_spec = None
        if is_curved:
            pts_o, pts_i = [], []
            for s_st in self.footprint.s_coords:
                if gs0 + 1e-5 < s_st < gs1 - 1e-5:
                    po_s, pi_s, _, _ = self._sample_pair_at_s(s_st)
                    pts_o.append(Vector((po_s.x, po_s.y, z_lo)))
                    pts_i.append(Vector((pi_s.x, pi_s.y, z_lo)))
            arc_spec = {
                "s0": gs0,
                "s1": gs1,
                "arc_length": gs1 - gs0,
                "pts_out": [Vector((po0.x, po0.y, z_lo))] + pts_o + [Vector((po1.x, po1.y, z_lo))],
                "pts_in": [Vector((pi0.x, pi0.y, z_lo))] + pts_i + [Vector((pi1.x, pi1.y, z_lo))],
            }

        mid_2d = 0.5 * (pom + pim)
        z_mid = 0.5 * (z_lo + z_hi)
        width_val = (gs1 - gs0) if is_curved else (po1 - po0).length

        nrm3 = Vector((nrm_m.x, nrm_m.y, 0.0)).normalized()
        u_axis3 = Vector((0.0, 0.0, 1.0)).cross(nrm3).normalized()
        rec = OpeningRecord(
            name=op_name,
            wall_id=wall_id,
            kind=str(kind),
            s0=gs0,
            s1=gs1,
            z_sill=z_lo,
            z_head=z_hi,
            center=Vector((mid_2d.x, mid_2d.y, z_mid)),
            width=width_val,
            height=z_hi - z_lo,
            wall_t=self.wall_t,
            normal_out=nrm3,
            tangent=Vector((tang_m.x, tang_m.y, 0.0)).normalized(),
            origin_sill=Vector((mid_2d.x, mid_2d.y, z_lo)),
            p_left_out=Vector((po0.x, po0.y, z_lo)),
            p_right_out=Vector((po1.x, po1.y, z_lo)),
            p_left_in=Vector((pi0.x, pi0.y, z_lo)),
            p_right_in=Vector((pi1.x, pi1.y, z_lo)),
            arc_spec=arc_spec,
            u_axis=u_axis3,
        )
        self._openings.append({"s0": gs0, "s1": gs1, "z0": z_lo, "z1": z_hi, "record": rec})
        self.openings[op_name] = rec
        return rec

    def add_exclusion_zone(
        self,
        wall_id: str | int | None,
        s0: float,
        s1: float,
        z0: float,
        z1: float,
        *,
        kind: str = "exclusion",
        name: str | None = None,
    ) -> dict[str, Any]:
        """Register a facade exclusion zone (louver vent, canopy bracket, conduit, signage) that horizontal trims avoid."""
        gs0, gs1 = self._resolve_s_interval(wall_id, s0, s1)
        z_lo, z_hi = float(min(z0, z1)), float(max(z0, z1))
        rec = {
            "name": name or f"{kind}_{len(self._exclusions) + 1:02d}",
            "wall_id": wall_id,
            "kind": str(kind),
            "s0": gs0,
            "s1": gs1,
            "z0": z_lo,
            "z1": z_hi,
        }
        self._exclusions.append(rec)
        return rec

    def _collect_trim_cuts(
        self,
        z_lo: float,
        z_hi: float,
        *,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        margin: float = 0.025,
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[tuple[float, float]]:
        """Return perimeter S cut intervals for every opening/exclusion overlapping `[z_lo, z_hi]`."""
        cuts: list[tuple[float, float]] = []
        m = max(0.0, float(margin))

        def _consume(item: Any) -> None:
            if item is None:
                return
            if isinstance(item, OpeningRecord):
                if item.z_head >= z_lo - m and item.z_sill <= z_hi + m:
                    cuts.append((item.s0 - m, item.s1 + m))
            elif isinstance(item, dict):
                iz0 = float(item.get("z0", item.get("z_sill", -1e9)))
                iz1 = float(item.get("z1", item.get("z_head", 1e9)))
                if iz1 < z_lo - m or iz0 > z_hi + m:
                    return
                if "s0" in item and "s1" in item:
                    wid = item.get("wall_id")
                    if wid is not None and wid != "perimeter":
                        gs0, gs1 = self._resolve_s_interval(wid, float(item["s0"]), float(item["s1"]))
                    else:
                        gs0, gs1 = float(item["s0"]), float(item["s1"])
                    cuts.append((gs0 - m, gs1 + m))
            elif isinstance(item, (tuple, list)) and len(item) >= 4:
                sa, sb, iz0, iz1 = float(item[0]), float(item[1]), float(item[2]), float(item[3])
                if iz1 >= z_lo - m and iz0 <= z_hi + m:
                    cuts.append((min(sa, sb) - m, max(sa, sb) + m))

        if respect_builder_openings:
            for op in self._openings:
                _consume(op["record"])
        if respect_builder_exclusions:
            for ex in self._exclusions:
                _consume(ex)
        for op in (openings or ()):
            _consume(op)
        for ex in (exclusion_zones or ()):
            _consume(ex)
        return cuts

    def add_horizontal_trim(
        self,
        bm: bmesh.types.BMesh,
        profile_2d: Sequence[tuple[float, float]],
        z_base: float,
        *,
        s0: float | None = None,
        s1: float | None = None,
        wall_id: str | int | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        mat_idx: int = 0,
        margin: float = 0.025,
        miter_limit: float = 4.0,
        cap_ends: bool = True,
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[bmesh.types.BMVert]:
        """Sweep a horizontal trim/belt-course/cornice along the wall perimeter, automatically
        segmenting and capping cleanly around every overlapping opening, vent, or exclusion zone."""
        prof = [(float(p[0]), float(p[1])) for p in profile_2d]
        if len(prof) < 2:
            return []
        z_lo = float(z_base) + min(p[1] for p in prof)
        z_hi = float(z_base) + max(p[1] for p in prof)

        if wall_id is not None and wall_id != "perimeter":
            seg = self.footprint.get_segment(wall_id)
            span_s0 = seg["s_start"] + (0.0 if s0 is None else float(s0))
            span_s1 = seg["s_end"] if s1 is None else (seg["s_start"] + float(s1))
            full_closed = False
        else:
            span_s0 = 0.0 if s0 is None else float(s0)
            span_s1 = self.footprint.total_length if s1 is None else float(s1)
            full_closed = (
                self.footprint.closed
                and abs(span_s0) < 1e-5
                and abs(span_s1 - self.footprint.total_length) < 1e-5
            )

        cuts = self._collect_trim_cuts(
            z_lo,
            z_hi,
            openings=openings,
            exclusion_zones=exclusion_zones,
            margin=margin,
            respect_builder_openings=respect_builder_openings,
            respect_builder_exclusions=respect_builder_exclusions,
        )
        # Wrap any cuts crossing the seam of a closed footprint
        total_l = self.footprint.total_length
        norm_cuts: list[tuple[float, float]] = []
        for ca, cb in cuts:
            if self.footprint.closed and ca < 0.0:
                norm_cuts.append((0.0, cb))
                norm_cuts.append((total_l + ca, total_l))
            elif self.footprint.closed and cb > total_l:
                norm_cuts.append((ca, total_l))
                norm_cuts.append((0.0, cb - total_l))
            else:
                norm_cuts.append((max(0.0, ca), min(total_l, cb)))

        if full_closed and not norm_cuts:
            return sweep_profile_along_path(
                bm,
                self.footprint,
                prof,
                closed_path=True,
                closed_profile=True,
                up_lock="+Z",
                mat_idx=mat_idx,
                miter_limit=miter_limit,
                cap_ends=False,
                z_base=z_base,
            )

        surviving = _subtract_intervals([(span_s0, span_s1)], norm_cuts, min_len=0.015)
        verts_out: list[bmesh.types.BMVert] = []
        for sa, sb in surviving:
            sub_fp = self.footprint.extract_subpath(sa, sb)
            verts_out.extend(
                sweep_profile_along_path(
                    bm,
                    sub_fp,
                    prof,
                    closed_path=False,
                    closed_profile=True,
                    up_lock="+Z",
                    mat_idx=mat_idx,
                    miter_limit=miter_limit,
                    cap_ends=cap_ends,
                    z_base=z_base,
                )
            )
        return verts_out

    def get_parapet_runs(self) -> list[dict[str, Any]]:
        """Return contiguous constant-height parapet runs `[s_start, s_end, z_top]` around the perimeter."""
        fp = self.footprint
        total_l = fp.total_length
        raw_s: list[float] = list(fp.s_coords)
        for a, b, _zh in self._parapet_overrides:
            raw_s.extend((a, b))
        raw_s.sort()
        s_breaks: list[float] = []
        for sv in raw_s:
            if sv < -1e-6 or sv > total_l + 1e-6:
                continue
            sc = max(0.0, min(total_l, sv))
            if not s_breaks or (sc - s_breaks[-1]) > 1e-5:
                s_breaks.append(sc)
        if not s_breaks or abs(s_breaks[-1] - total_l) > 1e-5:
            s_breaks.append(total_l)

        runs: list[dict[str, Any]] = []
        for j in range(len(s_breaks) - 1):
            sa, sb = s_breaks[j], s_breaks[j + 1]
            if sb - sa < 1e-5:
                continue
            zt = self._z_top_at(0.5 * (sa + sb))
            if runs and abs(runs[-1]["z_top"] - zt) < 1e-4 and abs(runs[-1]["s_end"] - sa) < 1e-5:
                runs[-1]["s_end"] = sb
            else:
                runs.append({"s_start": sa, "s_end": sb, "z_top": zt})
        return runs

    def get_parapet_steps(self) -> list[dict[str, Any]]:
        """Return every parapet height transition `(z_low -> z_high)` along the perimeter."""
        runs = self.get_parapet_runs()
        if len(runs) <= 1:
            return []
        steps: list[dict[str, Any]] = []
        n_runs = len(runs)
        check_count = n_runs if self.footprint.closed else (n_runs - 1)
        for idx in range(check_count):
            r_cur = runs[idx]
            r_nxt = runs[(idx + 1) % n_runs]
            dz = r_nxt["z_top"] - r_cur["z_top"]
            if abs(dz) < 1e-4:
                continue
            s_step = r_cur["s_end"]
            if self.footprint.closed and idx == n_runs - 1:
                s_step = 0.0
            po, pi, tang, nrm = self._sample_pair_at_s(s_step)
            z_low = min(r_cur["z_top"], r_nxt["z_top"])
            z_high = max(r_cur["z_top"], r_nxt["z_top"])
            high_dir = 1.0 if dz > 0.0 else -1.0
            steps.append(
                {
                    "s": float(s_step),
                    "z_low": float(z_low),
                    "z_high": float(z_high),
                    "p_out": po,
                    "p_in": pi,
                    "tangent": tang,
                    "normal_out": nrm,
                    "high_dir": high_dir,
                    "wall_t": float(self.wall_t),
                }
            )
        return steps

    def build_parapet_coping(
        self,
        bm: bmesh.types.BMesh,
        *,
        drip_out: float = 0.044,
        drip_in: float = 0.042,
        skirt_drop: float = 0.024,
        cap_height: float = 0.076,
        step_flash_proj: float = 0.032,
        mat_idx: int = 0,
        exclude_s_ranges: Sequence[tuple[float, float]] | None = None,
        miter_limit: float = 4.0,
    ) -> dict[str, Any]:
        """Sweep horizontal parapet coping on every constant-height run AND emit a continuous
        solid vertical return coping flashing cap across every parapet step (`z_low -> z_high`)."""
        return build_parapet_coping_bmesh(
            bm,
            self,
            drip_out=drip_out,
            drip_in=drip_in,
            skirt_drop=skirt_drop,
            cap_height=cap_height,
            step_flash_proj=step_flash_proj,
            mat_idx=mat_idx,
            exclude_s_ranges=exclude_s_ranges,
            miter_limit=miter_limit,
        )

    def add_plinth(
        self,
        bm: bmesh.types.BMesh,
        *,
        ground_z: float | None = None,
        height: float = 0.36,
        projection: float = 0.055,
        embed_wall: float = 0.020,
        embed_below: float = 0.0,
        top_bevel: float = 0.014,
        mat_idx: int = 0,
        s0: float | None = None,
        s1: float | None = None,
        wall_id: str | int | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        margin: float = 0.025,
    ) -> list[bmesh.types.BMVert]:
        """Build a flush-grounded base plinth strictly anchored to `ground_z` (zero floating gap!)."""
        gz = float(self.z_bot if ground_z is None else ground_z)
        h_eff = max(0.05, float(height)) + max(0.0, float(embed_below))
        z_start = gz - max(0.0, float(embed_below))
        proj = max(0.012, float(projection))
        bev = min(max(0.004, float(top_bevel)), h_eff * 0.25, proj * 0.5)
        # Step the hidden inside-wall anchor tail 3 mm up so plinth underside NEVER coplanarly z-fights
        # with WallShellBuilder's bottom cap at `z_bot == ground_z`, while exterior base sits flush at `ground_z`!
        ew = max(0.005, float(embed_wall))
        plinth_prof = [
            (-ew, 0.003),
            (0.002, 0.003),
            (0.002, 0.0),
            (proj, 0.0),
            (proj, h_eff - bev),
            (proj - bev, h_eff),
            (-ew, h_eff),
        ]
        return self.add_horizontal_trim(
            bm,
            plinth_prof,
            z_base=z_start,
            s0=s0,
            s1=s1,
            wall_id=wall_id,
            openings=openings,
            exclusion_zones=exclusion_zones,
            mat_idx=mat_idx,
            margin=margin,
            cap_ends=True,
        )

    def add_facade_pilasters(
        self,
        bm: bmesh.types.BMesh,
        wall_id: str | int | None,
        s_positions: Sequence[float],
        *,
        width: float = 0.28,
        projection: float = 0.085,
        z_top: float,
        ground_z: float | None = None,
        plinth_top_z: float | None = None,
        plinth_proj: float | None = None,
        seat_mode: str = "auto",
        capital_h: float = 0.0,
        capital_proj: float | None = None,
        mat_idx: int = 0,
        mat_pedestal: int | None = None,
        bevel: float = 0.006,
    ) -> list[dict[str, Any]]:
        """Build facade pilasters with GUARANTEED structural underside support (zero floating cantilevers!)."""
        return add_facade_pilasters_bmesh(
            bm,
            self,
            wall_id,
            s_positions,
            width=width,
            projection=projection,
            z_top=z_top,
            ground_z=float(self.z_bot if ground_z is None else ground_z),
            plinth_top_z=plinth_top_z,
            plinth_proj=plinth_proj,
            seat_mode=seat_mode,
            capital_h=capital_h,
            capital_proj=capital_proj,
            mat_idx=mat_idx,
            mat_pedestal=mat_pedestal,
            bevel=bevel,
        )

    def build(self, bm: bmesh.types.BMesh, *, uv_scale: float = 0.25) -> list[bmesh.types.BMVert]:
        """Generate the welded all-quad monolithic wall shell into `bm`."""
        fp = self.footprint
        total_l = fp.total_length

        # 1. Collect & deduplicate all horizontal perimeter breakpoints S
        raw_s: list[float] = list(fp.s_coords)
        for op in self._openings:
            raw_s.extend((op["s0"], op["s1"]))
        for a, b, _zh in self._parapet_overrides:
            raw_s.extend((a, b))
        raw_s.sort()
        s_breaks: list[float] = []
        for s_val in raw_s:
            if s_val < -1e-6 or s_val > total_l + 1e-6:
                continue
            sc = max(0.0, min(total_l, s_val))
            if not s_breaks or (sc - s_breaks[-1]) > 1e-5:
                s_breaks.append(sc)
        if abs(s_breaks[-1] - total_l) > 1e-5:
            s_breaks.append(total_l)

        n_cols = len(s_breaks) - 1
        if n_cols < 1:
            return []

        # Sample outer & inner 2D coordinates at every S breakpoint
        n_s_verts = n_cols if fp.closed else (n_cols + 1)
        out_xy: list[Vector] = []
        in_xy: list[Vector] = []
        for j in range(n_s_verts):
            po, pi, _, _ = self._sample_pair_at_s(s_breaks[j])
            out_xy.append(po)
            in_xy.append(pi)

        # 2. Evaluate constant parapet top Z per column & collect global sorted Z breakpoints
        col_z_top: list[float] = []
        raw_z: list[float] = [self.z_bot]
        for j in range(n_cols):
            s_mid = 0.5 * (s_breaks[j] + s_breaks[j + 1])
            zt = self._z_top_at(s_mid)
            if zt <= self.z_bot + 1e-4:
                zt = self.z_bot + 0.1
            col_z_top.append(zt)
            raw_z.append(zt)
        for op in self._openings:
            raw_z.extend((op["z0"], op["z1"]))
        raw_z.sort()
        z_breaks: list[float] = []
        for zv in raw_z:
            if zv < self.z_bot - 1e-6:
                continue
            zc = max(self.z_bot, zv)
            if not z_breaks or (zc - z_breaks[-1]) > 1e-5:
                z_breaks.append(zc)
        n_rows = len(z_breaks) - 1
        if n_rows < 1:
            return []

        # 3. Build 2D boolean solid occupancy grid[j][k]
        solid: list[list[bool]] = [[False] * n_rows for _ in range(n_cols)]
        for j in range(n_cols):
            sa, sb = s_breaks[j], s_breaks[j + 1]
            s_mid = 0.5 * (sa + sb)
            zt = col_z_top[j]
            for k in range(n_rows):
                za, zb = z_breaks[k], z_breaks[k + 1]
                z_mid = 0.5 * (za + zb)
                if zb > zt + 1e-5:
                    solid[j][k] = False
                    continue
                in_opening = False
                for op in self._openings:
                    if (op["s0"] - 1e-5 <= s_mid <= op["s1"] + 1e-5) and (
                        op["z0"] - 1e-5 <= z_mid <= op["z1"] + 1e-5
                    ):
                        in_opening = True
                        break
                solid[j][k] = not in_opening

        # 4. Lazy shared vertex pool indexed by (side, s_idx, z_idx) -> zero T-junctions!
        v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

        def _get_v(side: int, j_idx: int, k_idx: int) -> bmesh.types.BMVert:
            jj = (j_idx % n_cols) if fp.closed else j_idx
            key = (side, jj, k_idx)
            v = v_cache.get(key)
            if v is None:
                xy = out_xy[jj] if side == 0 else in_xy[jj]
                v = bm.verts.new((xy.x, xy.y, z_breaks[k_idx]))
                v_cache[key] = v
            return v

        created_faces: list[bmesh.types.BMFace] = []
        flip_wind = fp.closed and not fp.is_ccw

        def _add_quad(verts4: tuple[bmesh.types.BMVert, ...], mat_idx: int) -> None:
            vs = tuple(reversed(verts4)) if flip_wind else verts4
            try:
                f = bm.faces.new(vs)
                f.material_index = mat_idx
                created_faces.append(f)
            except ValueError:
                pass

        for j in range(n_cols):
            jn = (j + 1) % n_cols if fp.closed else (j + 1)
            j_prev = (j - 1) % n_cols if fp.closed else (j - 1)
            j_next = (j + 1) % n_cols if fp.closed else (j + 1)
            for k in range(n_rows):
                if not solid[j][k]:
                    continue

                vo_bl = _get_v(0, j, k)
                vo_br = _get_v(0, jn, k)
                vo_tr = _get_v(0, jn, k + 1)
                vo_tl = _get_v(0, j, k + 1)
                vi_bl = _get_v(1, j, k)
                vi_br = _get_v(1, jn, k)
                vi_tr = _get_v(1, jn, k + 1)
                vi_tl = _get_v(1, j, k + 1)

                # 1. Outer & Inner vertical faces
                _add_quad((vo_bl, vo_br, vo_tr, vo_tl), self.mat_ext)
                _add_quad((vi_br, vi_bl, vi_tl, vi_tr), self.mat_int)

                # 2. Bottom cap or opening header reveal
                if k == 0 or not solid[j][k - 1]:
                    mat_b = self.mat_bot if k == 0 else self.mat_reveal
                    _add_quad((vi_bl, vi_br, vo_br, vo_bl), mat_b)

                # 3. Top cap or opening sill reveal
                is_parapet_top = (k == n_rows - 1) or (z_breaks[k + 1] >= col_z_top[j] - 1e-5)
                if k == n_rows - 1 or not solid[j][k + 1]:
                    mat_t = self.mat_top if is_parapet_top else self.mat_reveal
                    _add_quad((vo_tl, vo_tr, vi_tr, vi_tl), mat_t)

                # 4. Left jamb / parapet step-riser / open start end-cap
                has_left = (fp.closed or j > 0) and solid[j_prev][k]
                if not has_left:
                    is_riser = (fp.closed or j > 0) and (z_breaks[k] >= col_z_top[j_prev] - 1e-5)
                    mat_l = self.mat_ext if (is_riser or (not fp.closed and j == 0)) else self.mat_reveal
                    _add_quad((vi_bl, vo_bl, vo_tl, vi_tl), mat_l)

                # 5. Right jamb / parapet step-riser / open end end-cap
                has_right = (fp.closed or j < n_cols - 1) and solid[j_next][k]
                if not has_right:
                    is_riser = (fp.closed or j < n_cols - 1) and (z_breaks[k] >= col_z_top[j_next] - 1e-5)
                    mat_r = self.mat_ext if (is_riser or (not fp.closed and j == n_cols - 1)) else self.mat_reveal
                    _add_quad((vo_br, vi_br, vi_tr, vo_tr), mat_r)

        if quadflow._island_signed_volume(bm.verts, created_faces) < -1e-11:
            bmesh.ops.reverse_faces(bm, faces=created_faces)
        for f in created_faces:
            f.normal_update()
        quadflow._apply_uv_rect_to_faces(bm, created_faces, "UVMap")
        return list(v_cache.values())


# ---------------------------------------------------------------------------
# Secondary Path: Blender 5.2/5.3 Clean MANIFOLD Collection Boolean
# ---------------------------------------------------------------------------

def apply_clean_boolean(
    ob: bpy.types.Object,
    cutters: Sequence[bpy.types.Object],
    *,
    operation: str = "DIFFERENCE",
    solver: str = "MANIFOLD",
    material_mode: str = "TRANSFER",
    weld_tol: float = 1e-5,
    remove_cutters: bool = False,
) -> dict[str, Any]:
    """Subtract/union/intersect `cutters` from `ob` in one Blender 5.x `MANIFOLD` Boolean pass (with `EXACT` fallback)."""
    cutter_list = [c for c in cutters if c is not None and c.type == "MESH"]
    if not cutter_list:
        return {"solver_used": solver, "non_manifold_edges": 0, "boundary_edges": 0, "watertight": True}

    core.ensure_object_mode()
    cut_col = bpy.data.collections.new("__vf_bool_cutters")
    bpy.context.scene.collection.children.link(cut_col)
    for c in cutter_list:
        if c.name not in cut_col.objects:
            cut_col.objects.link(c)

    def _run_solver(solver_name: str) -> tuple[bpy.types.Mesh, int, int]:
        mod = ob.modifiers.new("VF_Cut", "BOOLEAN")
        mod.operation = str(operation).upper()
        mod.operand_type = "COLLECTION"
        mod.collection = cut_col
        mod.solver = str(solver_name).upper()
        mod.material_mode = str(material_mode).upper()
        if mod.solver == "EXACT":
            mod.use_self = True
            mod.use_hole_tolerant = True
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        eval_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        ob.modifiers.remove(mod)

        bm = bmesh.new()
        bm.from_mesh(eval_me)
        if weld_tol > 0.0:
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
        bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=max(weld_tol, 1e-7))
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
        quadflow.ensure_all_islands_outward(bm)
        nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
        bd = sum(1 for e in bm.edges if e.is_boundary)
        bm.to_mesh(eval_me)
        bm.free()
        eval_me.update()
        return eval_me, nm, bd

    used_solver = str(solver).upper()
    try:
        new_me, nm, bd = _run_solver(used_solver)
        if (nm > 0 or bd > 0 or len(new_me.polygons) == 0) and used_solver != "EXACT":
            bpy.data.meshes.remove(new_me)
            used_solver = "EXACT"
            new_me, nm, bd = _run_solver("EXACT")

        old_me = ob.data
        old_name = old_me.name
        ob.data = new_me
        if old_me.users == 0:
            bpy.data.meshes.remove(old_me)
        new_me.name = old_name
        return {
            "solver_used": used_solver,
            "non_manifold_edges": nm,
            "boundary_edges": bd,
            "watertight": (nm == 0 and bd == 0),
        }
    finally:
        for c in cutter_list:
            if c.name in cut_col.objects:
                cut_col.objects.unlink(c)
        bpy.data.collections.remove(cut_col)
        if remove_cutters:
            for c in cutter_list:
                c_me = c.data
                bpy.data.objects.remove(c, do_unlink=True)
                if c_me is not None and c_me.users == 0:
                    bpy.data.meshes.remove(c_me)


# ---------------------------------------------------------------------------
# sweep_profile_along_path — Single Welded Mitered Trim, Eyebrows & Copings
# ---------------------------------------------------------------------------

def _segment_2d_box_cuts(
    fp: Footprint2D,
    bx0: float,
    bx1: float,
    by0: float,
    by1: float,
) -> list[tuple[float, float]]:
    """Intersect every edge of `fp` against 2D AABB `[bx0, bx1] x [by0, by1]` -> perimeter S cut intervals."""
    cuts: list[tuple[float, float]] = []
    n = len(fp.points)
    edge_count = n if fp.closed else n - 1
    for i in range(edge_count):
        x0, y0 = fp.points[i]
        x1, y1 = fp.points[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        t0, t1 = 0.0, 1.0
        ok = True
        for p_val, q_val in (
            (-dx, x0 - bx0),
            (dx, bx1 - x0),
            (-dy, y0 - by0),
            (dy, by1 - y0),
        ):
            if abs(p_val) < 1e-12:
                if q_val < 0.0:
                    ok = False
                    break
            else:
                r = q_val / p_val
                if p_val < 0.0:
                    if r > t1:
                        ok = False
                        break
                    if r > t0:
                        t0 = r
                else:
                    if r < t0:
                        ok = False
                        break
                    if r < t1:
                        t1 = r
        if ok and t1 > t0 + 1e-6:
            sa = fp.s_coords[i]
            sb = fp.s_coords[i + 1]
            cuts.append((sa + (sb - sa) * t0, sa + (sb - sa) * t1))
    return cuts


def sweep_profile_along_path(
    bm: bmesh.types.BMesh,
    path_pts: Footprint2D | Sequence[Any],
    profile_2d: Sequence[tuple[float, float]],
    *,
    closed_path: bool | None = None,
    closed_profile: bool = True,
    up_lock: str | None = "+Z",
    mat_idx: int = 0,
    miter_limit: float = 4.0,
    cap_ends: bool = True,
    z_base: float = 0.0,
    openings: Sequence[Any] | None = None,
    exclusion_zones: Sequence[Any] | None = None,
    clearance_margin: float = 0.020,
) -> list[bmesh.types.BMVert]:
    """Sweep a 2D cross-section `[(d_out, dz), ...]` cleanly along a 2D/3D path with exact miters.

    - In Architectural Horizontal Mode (`up_lock="+Z"`): scales outward offset `d_out` by the exact
      miter factor `k = 1 / max(m · n_edge, 1 / miter_limit)` at corners and rolls G1-smoothly
      around curved Streamline Moderne corners (zero stepped joints, zero overlapping boxes!).
      When `openings` or `exclusion_zones` are supplied, automatically segments & caps the trim
      cleanly around every overlapping opening, louver vent, or bracket exclusion zone!
    - In General 3D Mode (`up_lock=None`): uses Wang 2008 Double-Reflection RMF + bisector miter
      projection so 3D bends never pinch to 70.7% thickness.
    """
    is_fp = isinstance(path_pts, Footprint2D)
    prof = [(float(p[0]), float(p[1])) for p in profile_2d]
    if len(prof) < 2:
        return []

    # Automatic opening / vent / exclusion segmentation in horizontal architectural mode
    if (
        (openings or exclusion_zones)
        and up_lock is not None
        and str(up_lock).upper() in ("+Z", "Z", "-Z")
    ):
        if is_fp:
            fp_src = path_pts
            c_src = fp_src.closed if closed_path is None else bool(closed_path)
            zb_eff = float(z_base)
        else:
            raw_v = [
                Vector((float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else float(z_base)))
                for p in path_pts
            ]
            if len(raw_v) < 2:
                return []
            c_src = False if closed_path is None else bool(closed_path)
            zb_eff = raw_v[0].z if (len(path_pts[0]) > 2 and abs(z_base) < 1e-9) else float(z_base)
            fp_src = Footprint2D([(v.x, v.y) for v in raw_v], closed=c_src)

        sign_z = -1.0 if str(up_lock).startswith("-") else 1.0
        z_vals = [zb_eff + sign_z * p[1] for p in prof]
        z_lo, z_hi = min(z_vals), max(z_vals)
        max_out = max(abs(p[0]) for p in prof)
        m = max(0.0, float(clearance_margin))
        cuts: list[tuple[float, float]] = []

        for item in list(openings or ()) + list(exclusion_zones or ()):
            if item is None:
                continue
            if isinstance(item, OpeningRecord):
                if item.z_head < z_lo - m or item.z_sill > z_hi + m:
                    continue
                pts_box = [item.p_left_out, item.p_right_out, item.p_left_in, item.p_right_in]
                bx0 = min(p.x for p in pts_box) - (m + max_out)
                bx1 = max(p.x for p in pts_box) + (m + max_out)
                by0 = min(p.y for p in pts_box) - (m + max_out)
                by1 = max(p.y for p in pts_box) + (m + max_out)
                cuts.extend(_segment_2d_box_cuts(fp_src, bx0, bx1, by0, by1))
            elif isinstance(item, dict):
                if "bbox_min" in item and "bbox_max" in item:
                    b0 = item["bbox_min"]
                    b1 = item["bbox_max"]
                    if float(b1[2]) < z_lo - m or float(b0[2]) > z_hi + m:
                        continue
                    cuts.extend(
                        _segment_2d_box_cuts(
                            fp_src,
                            float(b0[0]) - (m + max_out),
                            float(b1[0]) + (m + max_out),
                            float(b0[1]) - (m + max_out),
                            float(b1[1]) + (m + max_out),
                        )
                    )
                elif "s0" in item and "s1" in item:
                    iz0 = float(item.get("z0", item.get("z_sill", -1e9)))
                    iz1 = float(item.get("z1", item.get("z_head", 1e9)))
                    if iz1 >= z_lo - m and iz0 <= z_hi + m:
                        cuts.append((float(item["s0"]) - m, float(item["s1"]) + m))
            elif isinstance(item, (tuple, list)) and len(item) >= 4:
                sa, sb, iz0, iz1 = float(item[0]), float(item[1]), float(item[2]), float(item[3])
                if iz1 >= z_lo - m and iz0 <= z_hi + m:
                    cuts.append((min(sa, sb) - m, max(sa, sb) + m))

        if cuts:
            surviving = _subtract_intervals([(0.0, fp_src.total_length)], cuts, min_len=0.015)
            out_verts: list[bmesh.types.BMVert] = []
            for sa, sb in surviving:
                sub_fp = fp_src.extract_subpath(sa, sb)
                out_verts.extend(
                    sweep_profile_along_path(
                        bm,
                        sub_fp,
                        prof,
                        closed_path=False,
                        closed_profile=closed_profile,
                        up_lock=up_lock,
                        mat_idx=mat_idx,
                        miter_limit=miter_limit,
                        cap_ends=cap_ends,
                        z_base=zb_eff,
                    )
                )
            return out_verts

    if is_fp:
        fp = path_pts
        c_path = fp.closed if closed_path is None else bool(closed_path)
        pts3 = [Vector((p[0], p[1], float(z_base))) for p in fp.points]
        ccw = fp.is_ccw
    else:
        c_path = False if closed_path is None else bool(closed_path)
        pts3 = [
            Vector((float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else float(z_base)))
            for p in path_pts
        ]
        # Remove consecutive duplicates
        clean3: list[Vector] = []
        for v in pts3:
            if not clean3 or (v - clean3[-1]).length > 1e-6:
                clean3.append(v)
        if c_path and len(clean3) > 2 and (clean3[-1] - clean3[0]).length <= 1e-6:
            clean3.pop()
        pts3 = clean3
        ccw = (_signed_area_2d([(v.x, v.y) for v in pts3]) >= 0.0) if c_path else True

    n_path = len(pts3)
    n_prof = len(prof)
    if n_path < 2 or n_prof < 2:
        return []

    # Compute profile perimeter coordinates for continuous V UVs
    prof_s = [0.0]
    for p in range(n_prof if closed_profile else n_prof - 1):
        pn = (p + 1) % n_prof
        prof_s.append(prof_s[-1] + math.hypot(prof[pn][0] - prof[p][0], prof[pn][1] - prof[p][1]))
    prof_perim = max(1e-5, prof_s[-1])

    arc_lens = [0.0]
    for i in range(1, n_path):
        arc_lens.append(arc_lens[-1] + (pts3[i] - pts3[i - 1]).length)
    total_len = arc_lens[-1] + ((pts3[0] - pts3[-1]).length if c_path else 0.0)

    min_dot = 1.0 / max(1.0, float(miter_limit))
    rings: list[list[bmesh.types.BMVert]] = []

    if up_lock is not None and str(up_lock).upper() in ("+Z", "Z", "-Z"):
        up_vec = Vector((0.0, 0.0, -1.0 if str(up_lock).startswith("-") else 1.0))
        edge_count = n_path if c_path else n_path - 1
        edge_norms = [
            _edge_outward_normal_2d((pts3[i].x, pts3[i].y), (pts3[(i + 1) % n_path].x, pts3[(i + 1) % n_path].y), ccw=ccw)
            for i in range(edge_count)
        ]
        for i in range(n_path):
            if not c_path and i == 0:
                m_vec = Vector((edge_norms[0].x, edge_norms[0].y, 0.0))
                scale = 1.0
            elif not c_path and i == n_path - 1:
                m_vec = Vector((edge_norms[-1].x, edge_norms[-1].y, 0.0))
                scale = 1.0
            else:
                np_e = edge_norms[(i - 1) % edge_count]
                nn_e = edge_norms[i % edge_count]
                bis = np_e + nn_e
                if bis.length < 1e-6:
                    m_vec = Vector((nn_e.x, nn_e.y, 0.0))
                    scale = 1.0
                else:
                    m2 = bis.normalized()
                    scale = 1.0 / max(m2.dot(np_e), min_dot)
                    m_vec = Vector((m2.x, m2.y, 0.0))
            p_base = pts3[i]
            rings.append([bm.verts.new(p_base + m_vec * (d_out * scale) + up_vec * dz) for d_out, dz in prof])
    else:
        frames = quadflow.compute_rmf_frames(pts3, closed=c_path)
        for i, (pt, tan, nrm, binrm, _s) in enumerate(frames):
            # Bisector miter compensation for 3D bends
            if c_path or (0 < i < n_path - 1):
                t_in = (pts3[i] - pts3[(i - 1) % n_path])
                t_out = (pts3[(i + 1) % n_path] - pts3[i])
                if t_in.length > 1e-7 and t_out.length > 1e-7:
                    t_in.normalize()
                    t_out.normalize()
                    cos_h = math.sqrt(max(0.0, 0.5 * (1.0 + max(-1.0, min(1.0, t_in.dot(t_out))))))
                    miter_s = 1.0 / max(cos_h, min_dot)
                    bend_axis = t_in.cross(t_out)
                    if bend_axis.length > 1e-6:
                        bend_axis.normalize()
                        bend_rad = tan.cross(bend_axis).normalized()
                        ring = []
                        for dx, dy in prof:
                            local = nrm * dx + binrm * dy
                            comp_r = local.dot(bend_rad)
                            local = local + bend_rad * (comp_r * (miter_s - 1.0))
                            ring.append(bm.verts.new(pt + local))
                        rings.append(ring)
                        continue
            rings.append([bm.verts.new(pt + nrm * dx + binrm * dy) for dx, dy in prof])

    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    denom = max(total_len, prof_perim, 1e-4)
    u_span = 0.996 * (total_len / denom)
    v_span = 0.996 * (prof_perim / denom)

    created_faces: list[bmesh.types.BMFace] = []
    seg_path_count = n_path if c_path else n_path - 1
    seg_prof_count = n_prof if closed_profile else n_prof - 1

    for i in range(seg_path_count):
        inext = (i + 1) % n_path
        s0 = arc_lens[i]
        s1 = total_len if (c_path and i == n_path - 1) else arc_lens[inext]
        u0 = 0.002 + u_span * (s0 / max(total_len, 1e-6))
        u1 = 0.002 + u_span * (s1 / max(total_len, 1e-6))
        for p in range(seg_prof_count):
            pn = (p + 1) % n_prof
            v0 = 0.002 + v_span * (prof_s[p] / prof_perim)
            v1 = 0.002 + v_span * (prof_s[p + 1] / prof_perim)
            f = bm.faces.new((rings[i][p], rings[inext][p], rings[inext][pn], rings[i][pn]))
            f.material_index = mat_idx
            for lp, uv_val in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_layer].uv = uv_val
            created_faces.append(f)

    if not c_path and closed_profile and cap_ends and n_prof >= 3:
        prof_vecs = [Vector((x, y, 0.0)) for x, y in prof]
        cap_tris = tessellate_polygon([prof_vecs])
        for i0, i1, i2 in cap_tris:
            p0, p1, p2 = prof[i0], prof[i1], prof[i2]
            area2 = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
            if abs(area2) < 1e-11:
                continue
            if area2 < 0.0:
                i1, i2 = i2, i1
            fs = bm.faces.new((rings[0][i0], rings[0][i2], rings[0][i1]))
            fs.material_index = mat_idx
            fe = bm.faces.new((rings[-1][i0], rings[-1][i1], rings[-1][i2]))
            fe.material_index = mat_idx
            created_faces.extend((fs, fe))

    if quadflow._island_signed_volume(bm.verts, created_faces) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created_faces)
    for f in created_faces:
        f.normal_update()
    return [v for rg in rings for v in rg]


# ---------------------------------------------------------------------------
# add_breeze_block_screen — Single Flush Welded Manifold Pierced Screen
# ---------------------------------------------------------------------------

def add_breeze_block_screen(
    bm: bmesh.types.BMesh,
    origin: Sequence[float],
    cols: int,
    rows: int,
    block_size: float = 0.30,
    depth: float = 0.11,
    facing_axis: str = "+Y",
    style: str = "quatrefoil",
    mat_idx: int = 0,
    n_ring: int = 24,
    *,
    height: float | None = None,
    yaw_rad: float | None = None,
    anchor: str = "bottom_center",
) -> list[bmesh.types.BMVert]:
    """Build an `cols x rows` pierced breeze-block masonry screen as ONE flush welded manifold mesh.

    Adjacent blocks share exact boundary vertices with ALL internal cell divider faces omitted:
    ZERO checkerboard depth stagger, ZERO coplanar z-fighting, 100% all-quad manifold!
    """
    nc = max(1, int(cols))
    nr = max(1, int(rows))
    bw = max(0.08, float(block_size))
    bh = max(0.08, float(block_size if height is None else height))
    hd = 0.5 * max(0.03, float(depth))
    bev_d = min(0.012, depth * 0.16)

    # Round n_ring up to a multiple of 4 so all 4 cell sides have identical m+1 shared boundary vertices
    m = max(3, int(round(max(12, int(n_ring)) / 4.0)))
    n_r = 4 * m

    # Normalized local cell outer perimeter coordinates in [-0.5, +0.5] x [-0.5, +0.5]
    # Ordering: Bottom (L->R), Right (B->T), Top (R->L), Left (T->B) — strictly CCW!
    outer_norm: list[tuple[float, float]] = []
    for k in range(m):
        t = k / m
        outer_norm.append((-0.5 + t, -0.5))
    for k in range(m):
        t = k / m
        outer_norm.append((0.5, -0.5 + t))
    for k in range(m):
        t = k / m
        outer_norm.append((0.5 - t, 0.5))
    for k in range(m):
        t = k / m
        outer_norm.append((-0.5, 0.5 - t))

    st_low = str(style).strip().lower()
    inner_norm: list[tuple[float, float]] = []
    inner_bev_norm: list[tuple[float, float]] = []
    for u_o, v_o in outer_norm:
        ang = math.atan2(v_o, u_o)
        ca, sa = math.cos(ang), math.sin(ang)
        if st_low == "diamond":
            # Diamond aperture (|u| + |v| = r_dia)
            r_dia = 0.36 / max(abs(ca) + abs(sa), 1e-6)
            r_bev = 0.405 / max(abs(ca) + abs(sa), 1e-6)
            inner_norm.append((max(-0.42, min(0.42, ca * r_dia)), max(-0.42, min(0.42, sa * r_dia))))
            inner_bev_norm.append((max(-0.46, min(0.46, ca * r_bev)), max(-0.46, min(0.46, sa * r_bev))))
        else:
            # Quatrefoil Art-Deco aperture
            lobe = abs(math.cos(2.0 * ang)) ** 1.45
            r_fac = 0.215 + 0.185 * lobe
            r_bev = min(0.455, r_fac + 0.028)
            inner_norm.append((ca * r_fac, sa * r_fac))
            inner_bev_norm.append((ca * r_bev, sa * r_bev))

    total_w = nc * bw
    total_h = nr * bh
    if anchor == "center":
        u_off, v_off = -0.5 * total_w, -0.5 * total_h
    elif anchor == "bottom_left":
        u_off, v_off = 0.0, 0.0
    else:  # bottom_center (default: flush at origin.z)
        u_off, v_off = -0.5 * total_w, 0.0

    if yaw_rad is not None:
        # Local +X = right, +Y = up (+Z world), +Z = outward normal rotated by yaw
        rot = Matrix.Rotation(float(yaw_rad), 3, "Z") @ quadflow._facing_basis("+Y")
    else:
        rot = quadflow._facing_basis(facing_axis)
    orig_v = Vector(origin)

    def _to_world(u: float, v: float, w: float) -> Vector:
        return (rot @ Vector((u, v, w))) + orig_v

    # Shared quantized outer boundary vertex grid (keys are exact integer grid indices (iu, iv, side))
    # iu in [0 .. nc*m], iv in [0 .. nr*m], side in {0: back(-hd), 1: front(+hd)}
    grid_v: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

    def _get_grid_v(iu: int, iv: int, front: int) -> bmesh.types.BMVert:
        key = (iu, iv, front)
        v = grid_v.get(key)
        if v is None:
            u = u_off + (iu / m) * bw
            vv = v_off + (iv / m) * bh
            w = hd if front else -hd
            v = bm.verts.new(_to_world(u, vv, w))
            grid_v[key] = v
        return v

    # Map outer ring index k -> integer grid offset (du, dv) in [0..m]
    ring_ij: list[tuple[int, int]] = []
    for k in range(m):
        ring_ij.append((k, 0))
    for k in range(m):
        ring_ij.append((m, k))
    for k in range(m):
        ring_ij.append((m - k, m))
    for k in range(m):
        ring_ij.append((0, m - k))

    created_faces: list[bmesh.types.BMFace] = []
    all_verts: list[bmesh.types.BMVert] = []

    for r in range(nr):
        for c in range(nc):
            cu = u_off + (c + 0.5) * bw
            cv = v_off + (r + 0.5) * bh

            vo_f = [_get_grid_v(c * m + du, r * m + dv, 1) for du, dv in ring_ij]
            vo_b = [_get_grid_v(c * m + du, r * m + dv, 0) for du, dv in ring_ij]
            vb_f = [bm.verts.new(_to_world(cu + u * bw, cv + v * bh, +hd)) for u, v in inner_bev_norm]
            vb_b = [bm.verts.new(_to_world(cu + u * bw, cv + v * bh, -hd)) for u, v in inner_bev_norm]
            vi_f = [bm.verts.new(_to_world(cu + u * bw, cv + v * bh, +hd - bev_d)) for u, v in inner_norm]
            vi_b = [bm.verts.new(_to_world(cu + u * bw, cv + v * bh, -hd + bev_d)) for u, v in inner_norm]
            all_verts.extend(vb_f + vb_b + vi_f + vi_b)

            for k in range(n_r):
                kn = (k + 1) % n_r
                # Front flat web + front chamfer
                created_faces.append(bm.faces.new((vo_f[k], vo_f[kn], vb_f[kn], vb_f[k])))
                created_faces.append(bm.faces.new((vb_f[k], vb_f[kn], vi_f[kn], vi_f[k])))
                # Back flat web + back chamfer
                created_faces.append(bm.faces.new((vo_b[kn], vo_b[k], vb_b[k], vb_b[kn])))
                created_faces.append(bm.faces.new((vb_b[kn], vb_b[k], vi_b[k], vi_b[kn])))
                # Inner through-aperture wall
                created_faces.append(bm.faces.new((vi_f[k], vi_f[kn], vi_b[kn], vi_b[k])))

                # Outer perimeter side walls ONLY on the exterior boundary of the screen!
                side_idx = k // m  # 0=bottom, 1=right, 2=top, 3=left
                on_ext = (
                    (side_idx == 0 and r == 0)
                    or (side_idx == 1 and c == nc - 1)
                    or (side_idx == 2 and r == nr - 1)
                    or (side_idx == 3 and c == 0)
                )
                if on_ext:
                    created_faces.append(bm.faces.new((vo_b[k], vo_b[kn], vo_f[kn], vo_f[k])))

    if quadflow._island_signed_volume(bm.verts, created_faces) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created_faces)
    for f in created_faces:
        f.material_index = mat_idx
        f.normal_update()
    quadflow._apply_uv_rect_to_faces(bm, created_faces, "UVMap")
    return list(grid_v.values()) + all_verts


# ---------------------------------------------------------------------------
# build_streetlight_fixture — Zero-Clip Curved RMF Arm + Cast Collar + Separate LED Lens
# ---------------------------------------------------------------------------

def build_streetlight_fixture(
    col: bpy.types.Collection,
    name: str,
    base_loc: Sequence[float],
    pole_h: float = 6.8,
    arm_reach: float = 2.6,
    arm_rise: float = 0.9,
    arm_yaw: float = 0.0,
    mat_pole: bpy.types.Material | None = None,
    mat_lens: bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    *,
    pole_r_bot: float = 0.095,
    pole_r_top: float = 0.062,
    arm_r: float = 0.040,
    asset_set: str = "street_hardware",
) -> tuple[bpy.types.Object, bpy.types.Object]:
    """Build a municipal streetlight with zero pole/LED clipping & separate `sc_role='neon'` LED diffuser.

    Engineering guarantees:
      - Base anchor plate rests flush at `base_loc.z` (`min_z == base_loc.z`).
      - Curved arm begins at outer pole wall (`x = r_pole * 0.65`, NEVER crossing centerline or exiting back)
        inside a revolved cast mast-clamping collar & sleeve.
      - Far end levels out horizontally into a rear slip-fitter tenon strictly BEHIND and ABOVE the
        cobra-head LED diffuser (`arm_max_x <= lens_min_x - 0.07 m`, `arm_min_z >= housing_bot_z + 0.015 m`).
      - Returns `(fixture_ob, lens_ob)` with `lens_ob['sc_role'] = 'neon'` and `lens_ob['vf_is_bulb'] = True`.
    """
    tier = detail.resolve_detail_tier(detail_tier)
    pole_segs = max(16, int(tier.hero_segs))
    tube_segs = max(int(tier.min_n_eff), int(tier.tube_segs))
    substeps = max(3, int(tier.substeps))
    bev_segs = max(1, int(tier.bevel_segs))

    ph = max(2.5, float(pole_h))
    reach = max(0.6, float(arm_reach))
    rise = max(0.15, float(arm_rise))
    rb = max(0.05, float(pole_r_bot))
    rt = max(0.035, min(rb, float(pole_r_top)))
    ar = max(0.022, min(rt * 0.85, float(arm_r)))

    z_attach = max(ph * 0.65, ph - 0.38)
    frac_att = z_attach / ph
    r_pole_att = rb + (rt - rb) * frac_att

    bm_fix = bmesh.new()

    # 1. Flush cast base plate + anchor bolts with washers + stepped architectural plinth + multi-ring tapered mast
    base_prof = [
        (0.0, 0.000),
        (rb * 1.1, 0.000),
        (rb * 2.15, 0.000),
        (rb * 2.15, 0.024),
        (rb * 2.08, 0.034),
        (rb * 1.72, 0.038),
        (rb * 1.66, 0.052),
        (rb * 1.62, 0.145),
        (rb * 1.54, 0.165),
        (rb * 1.44, 0.215),
        (rb * 1.40, 0.520),
        (rb * 1.32, 0.565),
        (rb * 1.18, 0.610),
        (rb * 1.08, 0.642),
        (rb * 1.02, 0.658),
        (rb * 0.60, 0.658),
        (0.0, 0.658),
    ]
    quadflow.add_revolved_profile(bm_fix, base_prof, segs=pole_segs, center=(0.0, 0.0, 0.0), mat_idx=0, cap_poles=False)
    bolt_segs = max(8, tube_segs // 2)
    for k in range(4):
        ang = k * (0.5 * math.pi) + 0.25 * math.pi
        bx, by = rb * 1.86 * math.cos(ang), rb * 1.86 * math.sin(ang)
        quadflow.add_cylinder(bm_fix, (bx, by, 0.016), (bx, by, 0.042), 0.022, 0.022, segs=bolt_segs, mat_idx=0)
        quadflow.add_cylinder(bm_fix, (bx, by, 0.040), (bx, by, 0.068), 0.015, 0.014, segs=6, mat_idx=0)

    # Multi-ring tapered mast pole (keeps clean quad density along shaft & prevents intra-mesh disparity) + top finial
    n_mast_rings = max(10, pole_segs // 2)
    z_m0 = 0.600
    mast_prof = [(0.0, z_m0), (rb * 0.96, z_m0)]
    for ri in range(1, n_mast_rings + 1):
        t_m = ri / n_mast_rings
        zm = z_m0 + (ph - z_m0) * t_m
        rm = rb * 0.96 + (rt - rb * 0.96) * t_m
        mast_prof.append((rm, zm))
    mast_prof.extend(
        [
            (rt * 1.15, ph + 0.008),
            (rt * 1.24, ph + 0.022),
            (rt * 1.22, ph + 0.044),
            (rt * 1.05, ph + 0.064),
            (rt * 0.62, ph + 0.092),
            (rt * 0.22, ph + 0.112),
            (0.0, ph + 0.118),
        ]
    )
    quadflow.add_revolved_profile(bm_fix, mast_prof, segs=pole_segs, center=(0.0, 0.0, 0.0), mat_idx=0, cap_poles=False)

    # Electrical handhole access cover plate on lower mast (z = 0.74..1.00) with beveled rim & fasteners
    r_hh = rb * 0.96 + (rt - rb * 0.96) * ((0.87 - z_m0) / max(ph - z_m0, 0.5))
    quadflow.add_box_bounds(
        bm_fix,
        -0.036, 0.036,
        -(r_hh + 0.012), -(r_hh - 0.012),
        0.74, 1.00,
        mat_idx=0, bevel=0.005, bevel_segments=bev_segs,
    )
    for z_scr in (0.78, 0.96):
        quadflow.add_cylinder(
            bm_fix, (0.0, -(r_hh + 0.006), z_scr), (0.0, -(r_hh + 0.018), z_scr),
            0.0065, 0.0055, segs=bolt_segs, mat_idx=0,
        )

    # 2. Cast mast-clamping band wrapping pole at z_attach + horizontal socket collar along +X
    quadflow.add_revolved_ring(
        bm_fix,
        (0.0, 0.0, z_attach),
        r_inner=r_pole_att * 0.85,
        r_outer=r_pole_att + 0.024,
        height=0.24,
        segs=pole_segs,
        bevel=0.008,
        mat_idx=0,
    )
    quadflow.add_pipe_socket_collar(
        bm_fix,
        origin=(r_pole_att - 0.008, 0.0, z_attach),
        axis=(1.0, 0.0, 0.0),
        r_pipe=ar,
        r_collar=ar * 1.48,
        length=0.12,
        flange_r=ar * 1.95,
        flange_t=0.026,
        segs=tube_segs,
        bevel=0.004,
        mat_idx=0,
        closed_back=False,
    )

    # 3. Smooth RMF curved davit arm: starts at x = r_pole_att * 0.65 (strictly outside centerline!)
    #    and levels horizontally at z_end = z_attach + rise, ending at x = reach.
    x_start = r_pole_att * 0.65
    z_end = z_attach + rise
    span_x = reach - x_start
    arm_pts = [
        (x_start, 0.0, z_attach),
        (x_start + span_x * 0.14, 0.0, z_attach + rise * 0.08),
        (x_start + span_x * 0.34, 0.0, z_attach + rise * 0.42),
        (x_start + span_x * 0.58, 0.0, z_attach + rise * 0.78),
        (x_start + span_x * 0.82, 0.0, z_attach + rise * 0.97),
        (reach - 0.14, 0.0, z_end),
        (reach, 0.0, z_end),
    ]
    arm_radii = [ar * 1.12, ar * 1.08, ar * 1.02, ar * 0.98, ar * 0.95, ar * 0.95, ar * 0.95]
    quadflow.add_spline_tube(
        bm_fix,
        arm_pts,
        arm_radii,
        segs=tube_segs,
        mat_idx=0,
        closed=False,
        cap_ends=True,
        substeps=substeps,
        up_hint=(0.0, 0.0, 1.0),
    )

    # 4. Rear slip-fitter clamping tenon + sculpted cobra-head luminaire housing
    #    Luminaire housing bottom is strictly BELOW the arm by >= 18 mm, and LED diffuser starts 90 mm FORWARD of arm end!
    z_house_bot = z_end - ar - 0.022
    quadflow.add_pipe_socket_collar(
        bm_fix,
        origin=(reach - 0.08, 0.0, z_end),
        axis=(1.0, 0.0, 0.0),
        r_pipe=ar * 0.95,
        r_collar=ar * 1.48,
        length=0.12,
        flange_r=ar * 1.72,
        flange_t=0.024,
        segs=tube_segs,
        bevel=0.004,
        mat_idx=0,
        closed_back=False,
    )
    # Clamping bolt lugs on rear slip-fitter
    for sy_b in (-1.0, 1.0):
        quadflow.add_cylinder(
            bm_fix,
            (reach - 0.035, sy_b * (ar * 1.35), z_end - 0.032),
            (reach - 0.035, sy_b * (ar * 1.35), z_end + 0.032),
            0.008, 0.008, segs=bolt_segs, mat_idx=0,
        )

    # Sculpted lofted cobra-head shell from x = reach - 0.01 to x = reach + 0.58
    x_sec_specs = [
        (reach - 0.01, 0.068, z_house_bot + 0.014, z_end + ar + 0.028),
        (reach + 0.04, 0.098, z_house_bot + 0.007, z_end + ar + 0.044),
        (reach + 0.09, 0.128, z_house_bot + 0.003, z_end + ar + 0.056),
        (reach + 0.16, 0.154, z_house_bot, z_end + ar + 0.064),
        (reach + 0.25, 0.162, z_house_bot, z_end + ar + 0.063),
        (reach + 0.34, 0.162, z_house_bot, z_end + ar + 0.058),
        (reach + 0.43, 0.148, z_house_bot + 0.002, z_end + ar + 0.048),
        (reach + 0.50, 0.124, z_house_bot + 0.006, z_end + ar + 0.035),
        (reach + 0.55, 0.088, z_house_bot + 0.012, z_end + ar + 0.022),
        (reach + 0.58, 0.052, z_house_bot + 0.016, z_end + ar + 0.014),
    ]
    n_c = max(pole_segs, tube_segs)
    cobra_rings = []
    for xs, hw_y, zb, zt in x_sec_specs:
        zc = 0.5 * (zb + zt)
        hz = 0.5 * (zt - zb)
        ring = []
        for k in range(n_c):
            ang = 2.0 * math.pi * k / n_c
            ca, sa = math.cos(ang), math.sin(ang)
            ly = hw_y * ca
            lz = zc + hz * (sa if sa >= 0 else -((-sa) ** 0.65))
            ring.append(Vector((xs, ly, lz)))
        cobra_rings.append(ring)
    quadflow.add_lofted_tube(
        bm_fix,
        cobra_rings,
        Vector((reach - 0.03, 0.0, z_end)),
        Vector((reach + 0.60, 0.0, z_house_bot + 0.024)),
        mat_idx=0,
    )
    # Upper cast-aluminum heatsink cooling fins along cobra-head roof + twist-lock photocell dome
    n_fins = 5 if tier.name == "low" else 7
    for fi in range(n_fins):
        fy = -0.084 + (0.168 * fi / max(n_fins - 1, 1))
        quadflow.add_box_bounds(
            bm_fix,
            reach + 0.11, reach + 0.45,
            fy - 0.005, fy + 0.005,
            z_end + ar + 0.040, z_end + ar + 0.075,
            mat_idx=0, bevel=0.002, bevel_segments=bev_segs,
        )
    # Twist-lock ANSI photocell sensor cap atop luminaire rear crown
    pc_z0 = z_end + ar + 0.052
    pc_prof = [
        (0.0, pc_z0), (0.034, pc_z0), (0.038, pc_z0 + 0.012),
        (0.038, pc_z0 + 0.054), (0.030, pc_z0 + 0.068), (0.014, pc_z0 + 0.074), (0.0, pc_z0 + 0.075),
    ]
    quadflow.add_revolved_profile(
        bm_fix, pc_prof, segs=tube_segs, center=(reach + 0.17, 0.0, 0.0), mat_idx=0, cap_poles=False
    )

    # Transform to world pose
    xf = Matrix.Translation(Vector(base_loc)) @ Matrix.Rotation(float(arm_yaw), 4, "Z")
    bmesh.ops.transform(bm_fix, matrix=xf, verts=list(bm_fix.verts))
    ob_fix = quadflow.finalize_part(
        bm_fix,
        name,
        col,
        mats=[mat_pole] if mat_pole is not None else None,
        smooth=True,
        sharp_angle=38.0,
        auto_uv=True,
        preserve_uvs=False,
        asset_set=asset_set,
    )
    ob_fix["vf_detail_class"] = "hero_prop"
    ob_fix["vf_fixture_type"] = "streetlight"
    ob_fix["vf_streetlight_arm_end_x_local"] = float(reach)
    ob_fix["vf_streetlight_pole_r_attach"] = float(r_pole_att)

    # 5. Separate LED diffuser lens object (`sc_role='neon'`, `vf_is_bulb=True`) strictly FORWARD of arm_end!
    #    Top of lens embeds 12 mm upward inside cobra housing (zero coplanar back-to-back with z_house_bot!)
    bm_lens = bmesh.new()
    lens_x0 = reach + 0.09  # 90 mm clear of arm_end (zero clipping!)
    lens_x1 = reach + 0.50
    quadflow.add_quad_grid_box(
        bm_lens,
        (0.5 * (lens_x0 + lens_x1), 0.0, z_house_bot + 0.001),
        (lens_x1 - lens_x0, 0.21, 0.024),
        segs=(6, 4, 1),
        radius=0.006,
        mat_idx=0,
    )
    bmesh.ops.transform(bm_lens, matrix=xf, verts=list(bm_lens.verts))
    ob_lens = quadflow.finalize_part(
        bm_lens,
        f"{name}_LED_Lens",
        col,
        mats=[mat_lens] if mat_lens is not None else None,
        smooth=True,
        sharp_angle=45.0,
        auto_uv=True,
        asset_set="neon_bulbs",
    )
    ob_lens["sc_role"] = "neon"
    ob_lens["vf_is_bulb"] = True
    ob_lens["vf_detail_class"] = "neon_bulbs"
    ob_lens["vf_fixture_parent"] = ob_fix.name
    return ob_fix, ob_lens


# ---------------------------------------------------------------------------
# Universal Architectural Detail Builders (Vents, Stepped Copings, Plinths, Pilasters, Rooftop HVAC)
# ---------------------------------------------------------------------------

def add_wall_louver_vent_bmesh(
    bm: bmesh.types.BMesh,
    opening: OpeningRecord | None = None,
    *,
    origin_sill: Sequence[float] | None = None,
    width: float | None = None,
    height: float | None = None,
    wall_t: float | None = None,
    normal_out: Sequence[float] | None = None,
    blade_count: int = 6,
    blade_pitch_deg: float = 32.0,
    flange_overlap: float = 0.024,
    frame_t: float = 0.042,
    mat_frame: int = 0,
    mat_blades: int = 1,
    wall_builder: WallShellBuilder | None = None,
    register_exclusion: bool = True,
) -> dict[str, Any]:
    """Build a crisp flanged recessed architectural louver vent into `bm` (zero trim/wall clipping).

    When bound to an `OpeningRecord` (preferred), aligns directly to the pierced wall cutout with
    `flange_overlap >= 18 mm` on exterior/interior faces and automatically registers an exclusion
    zone on `wall_builder` so subsequent `add_horizontal_trim` calls never slice across the vent!
    """
    if opening is not None:
        orig = opening.origin_sill.copy()
        w = float(opening.width)
        h = float(opening.height)
        wt = float(opening.wall_t)
        nrm = Vector((opening.normal_out.x, opening.normal_out.y, 0.0)).normalized()
        op_name = opening.name
    else:
        if origin_sill is None or width is None or height is None:
            raise ValueError("add_wall_louver_vent requires either `opening` or (`origin_sill`, `width`, `height`).")
        orig = Vector(origin_sill)
        w = float(width)
        h = float(height)
        wt = float(wall_t if wall_t is not None else 0.28)
        n_raw = Vector(normal_out if normal_out is not None else (0.0, 1.0, 0.0))
        nrm = Vector((n_raw.x, n_raw.y, 0.0)).normalized()
        op_name = "wall_vent"

    z_up = Vector((0.0, 0.0, 1.0))
    x_dir = nrm.cross(z_up).normalized()
    yaw = math.atan2(x_dir.y, x_dir.x)
    xf = Matrix.Translation(orig) @ Matrix.Rotation(yaw, 4, "Z")

    hw = 0.5 * w
    ft = min(max(0.026, float(frame_t)), w * 0.14, h * 0.18)
    flap = max(0.018, float(flange_overlap))
    frame_d = wt + 0.024
    y_ext = 0.5 * wt
    y_int = -0.5 * wt

    bm_loc = bmesh.new()
    # 1. Full-depth jambs & tucked sill/head throat (zero shared corner verts!)
    for sx in (-1.0, 1.0):
        x0 = (hw - ft) if sx > 0 else (-hw - 0.008)
        x1 = (hw + 0.008) if sx > 0 else (-hw + ft)
        quadflow.add_box_bounds(
            bm_loc, x0, x1, -0.5 * frame_d, 0.5 * frame_d, -0.006, h + 0.006, mat_idx=mat_frame, bevel=0.002
        )
    quadflow.add_box_bounds(
        bm_loc, -(hw - ft + 0.010), hw - ft + 0.010,
        -0.5 * frame_d + 0.004, 0.5 * frame_d - 0.004,
        -0.006, ft, mat_idx=mat_frame, bevel=0.002,
    )
    quadflow.add_box_bounds(
        bm_loc, -(hw - ft + 0.010), hw - ft + 0.010,
        -0.5 * frame_d + 0.004, 0.5 * frame_d - 0.004,
        h - ft, h + 0.006, mat_idx=mat_frame, bevel=0.002,
    )

    # 2. Exterior & interior perimeter casing flanges overlapping masonry >= 18 mm (stepped proud -> 0 ZF!)
    for y_face, sgn_y in ((y_ext, 1.0), (y_int, -1.0)):
        fy0 = y_face - 0.004 if sgn_y > 0 else y_face - 0.018
        fy1 = y_face + 0.018 if sgn_y > 0 else y_face + 0.004
        for sx in (-1.0, 1.0):
            fx0 = (hw - ft + 0.004) if sx > 0 else (-hw - flap)
            fx1 = (hw + flap) if sx > 0 else (-hw + ft - 0.004)
            quadflow.add_box_bounds(bm_loc, fx0, fx1, fy0, fy1, -flap, h + flap, mat_idx=mat_frame, bevel=0.002)
        quadflow.add_box_bounds(
            bm_loc, -(hw - ft + 0.008), hw - ft + 0.008, fy0 + 0.002, fy1 - 0.002, -flap, ft - 0.004, mat_idx=mat_frame, bevel=0.002
        )
        quadflow.add_box_bounds(
            bm_loc, -(hw - ft + 0.008), hw - ft + 0.008, fy0 + 0.002, fy1 - 0.002, h - ft + 0.004, h + flap, mat_idx=mat_frame, bevel=0.002
        )

    # 3. Rain-shedding angled louver blades cleanly tucked into jambs
    n_blades = max(2, int(blade_count))
    clear_w = max(0.08, w - 2.0 * ft)
    clear_h = max(0.08, h - 2.0 * ft)
    pitch_rad = math.radians(abs(float(blade_pitch_deg)))
    blade_d = min(0.095, wt * 0.45)
    for bi in range(n_blades):
        frac = (bi + 0.5) / n_blades
        bz = ft + frac * clear_h
        quadflow.add_box(
            bm_loc,
            (0.0, 0.5 * wt - 0.5 * blade_d - 0.012, bz),
            (clear_w + 0.012, blade_d, 0.014),
            mat_idx=mat_blades,
            rot_euler=(pitch_rad, 0.0, 0.0),
            bevel=0.0015,
        )

    bmesh.ops.transform(bm_loc, matrix=xf, verts=list(bm_loc.verts))
    quadflow.ensure_all_islands_outward(bm_loc)

    # Copy into target bm
    vmap = {v: bm.verts.new(v.co) for v in bm_loc.verts}
    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    src_uv = bm_loc.loops.layers.uv.get("UVMap")
    for f in bm_loc.faces:
        nf = bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        if src_uv is not None:
            for slp, dlp in zip(f.loops, nf.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()
    xs = [v.co.x for v in bm_loc.verts]
    ys = [v.co.y for v in bm_loc.verts]
    zs = [v.co.z for v in bm_loc.verts]
    bm_loc.free()

    bbox_min = [min(xs), min(ys), min(zs)]
    bbox_max = [max(xs), max(ys), max(zs)]

    if register_exclusion and wall_builder is not None and opening is not None:
        wall_builder.add_exclusion_zone(
            "perimeter",
            max(0.0, opening.s0 - flap),
            min(wall_builder.footprint.total_length, opening.s1 + flap),
            opening.z_sill - flap,
            opening.z_head + flap,
            kind="wall_vent",
            name=f"{op_name}_exclusion",
        )

    return {
        "name": op_name,
        "opening": opening,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "z0": bbox_min[2],
        "z1": bbox_max[2],
        "flange_overlap": flap,
    }


def add_wall_louver_vent(
    col: bpy.types.Collection,
    name: str,
    opening: OpeningRecord | None = None,
    *,
    origin_sill: Sequence[float] | None = None,
    width: float | None = None,
    height: float | None = None,
    wall_t: float | None = None,
    normal_out: Sequence[float] | None = None,
    blade_count: int = 6,
    blade_pitch_deg: float = 32.0,
    flange_overlap: float = 0.024,
    frame_t: float = 0.042,
    mats: Sequence[bpy.types.Material | None] | None = None,
    wall_builder: WallShellBuilder | None = None,
    register_exclusion: bool = True,
    asset_set: str = "architecture_trim",
) -> bpy.types.Object:
    """Create a standalone tagged louver vent object (`vf_arch_role='wall_vent'`) and register its trim exclusion."""
    bm = bmesh.new()
    info = add_wall_louver_vent_bmesh(
        bm,
        opening=opening,
        origin_sill=origin_sill,
        width=width,
        height=height,
        wall_t=wall_t,
        normal_out=normal_out,
        blade_count=blade_count,
        blade_pitch_deg=blade_pitch_deg,
        flange_overlap=flange_overlap,
        frame_t=frame_t,
        mat_frame=0,
        mat_blades=1 if (mats and len(mats) > 1) else 0,
        wall_builder=wall_builder,
        register_exclusion=register_exclusion,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=list(mats) if mats else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        asset_set=asset_set,
    )
    ob["vf_arch_role"] = "wall_vent"
    ob["vf_detail_class"] = "secondary_prop"
    if opening is not None:
        ob["vf_opening_id"] = opening.name
        ob["vf_opening_name"] = opening.name
    ob["vf_vent_bounds_z"] = [round(info["z0"], 5), round(info["z1"], 5)]
    return ob


def build_parapet_coping_bmesh(
    bm: bmesh.types.BMesh,
    wall_builder: WallShellBuilder,
    *,
    drip_out: float = 0.044,
    drip_in: float = 0.042,
    skirt_drop: float = 0.024,
    cap_height: float = 0.076,
    step_flash_proj: float = 0.032,
    mat_idx: int = 0,
    exclude_s_ranges: Sequence[tuple[float, float]] | None = None,
    miter_limit: float = 4.0,
) -> dict[str, Any]:
    """Sweep continuous horizontal parapet coping along every constant-height parapet run AND
    emit a watertight vertical return coping flashing cap across every parapet step (`z_low -> z_high`).

    Eliminates exposed masonry risers, inside-corner bevel notches, and overhanging floating coping ends!
    """
    wt = float(wall_builder.wall_t)
    d_out = max(0.018, float(drip_out))
    d_in = max(0.018, float(drip_in))
    s_drop = max(0.012, float(skirt_drop))
    c_h = max(0.030, float(cap_height))
    bev = min(0.012, c_h * 0.25)

    coping_prof = [
        (-wt - d_in, -s_drop),
        (-wt - d_in, c_h - bev),
        (-wt - d_in + bev, c_h),
        (d_out - bev, c_h),
        (d_out, c_h - bev),
        (d_out, -s_drop),
    ]

    runs = wall_builder.get_parapet_runs()
    steps = wall_builder.get_parapet_steps()
    cuts = [(float(min(a, b)), float(max(a, b))) for a, b in (exclude_s_ranges or ())]

    # If closed footprint has a single uniform height and zero exclusions, sweep one closed mitered loop!
    if wall_builder.footprint.closed and len(runs) == 1 and not cuts:
        sweep_profile_along_path(
            bm,
            wall_builder.footprint,
            coping_prof,
            closed_path=True,
            closed_profile=True,
            up_lock="+Z",
            mat_idx=mat_idx,
            miter_limit=miter_limit,
            cap_ends=False,
            z_base=runs[0]["z_top"],
        )
        return {"runs": runs, "steps": [], "step_count": 0}

    # Collect surviving constant-height segments (cleanly segmented by any excluded ranges such as a marquee tower)
    total_l = float(wall_builder.footprint.total_length)
    active_step_s: list[float] = []
    for st in steps:
        s_step = float(st["s"])
        if not any(ca + 1e-4 < s_step < cb - 1e-4 for ca, cb in cuts):
            active_step_s.append(s_step)

    def _near_step(s_val: float) -> bool:
        for ss in active_step_s:
            if abs(s_val - ss) < 1e-4:
                return True
            if wall_builder.footprint.closed and ss < 1e-4 and abs(s_val - total_l) < 1e-4:
                return True
            if wall_builder.footprint.closed and abs(ss - total_l) < 1e-4 and s_val < 1e-4:
                return True
        return False

    # Trim coping run ends 6 mm back from vertical step risers (100% covered inside vertical return flashing
    # saddle `-flash_proj .. +0.016`) so end-caps NEVER lie 0.000 m back-to-back against WallShellBuilder risers!
    step_trim = 0.006
    seg_list: list[dict[str, Any]] = []
    for run in runs:
        surviving = _subtract_intervals([(run["s_start"], run["s_end"])], cuts, min_len=0.02)
        for sa, sb in surviving:
            sa_eff, sb_eff = float(sa), float(sb)
            if _near_step(sa_eff) and (sb_eff - sa_eff) > (2.0 * step_trim + 0.02):
                sa_eff += step_trim
            if _near_step(sb_eff) and (sb_eff - sa_eff) > (2.0 * step_trim + 0.02):
                sb_eff -= step_trim
            if sb_eff - sa_eff > 0.015:
                seg_list.append({"sa": sa_eff, "sb": sb_eff, "z_top": float(run["z_top"])})

    # Merge wrap-around closed-footprint segments sharing identical `z_top` across s=0 / s=total_l
    # into ONE continuous mitered subpath (eliminates overlapping corner end-caps at s=0!).
    merged_wrap_fp: tuple[Footprint2D, float] | None = None
    if wall_builder.footprint.closed and len(seg_list) >= 2:
        idx_start = next((i for i, sg in enumerate(seg_list) if sg["sa"] < 1e-4), None)
        idx_end = next((i for i, sg in enumerate(seg_list) if abs(sg["sb"] - total_l) < 1e-4), None)
        if (
            idx_start is not None
            and idx_end is not None
            and idx_start != idx_end
            and abs(seg_list[idx_start]["z_top"] - seg_list[idx_end]["z_top"]) < 1e-4
        ):
            sg_end = seg_list[idx_end]
            sg_start = seg_list[idx_start]
            fp_a = wall_builder.footprint.extract_subpath(sg_end["sa"], sg_end["sb"])
            fp_b = wall_builder.footprint.extract_subpath(sg_start["sa"], sg_start["sb"])
            comb_pts = list(fp_a.points) + list(fp_b.points[1:])
            merged_wrap_fp = (
                Footprint2D(comb_pts, closed=False, is_ccw=wall_builder.footprint.is_ccw),
                sg_start["z_top"],
            )
            seg_list = [sg for i, sg in enumerate(seg_list) if i not in (idx_start, idx_end)]

    for sg in seg_list:
        sub_fp = wall_builder.footprint.extract_subpath(sg["sa"], sg["sb"])
        sweep_profile_along_path(
            bm,
            sub_fp,
            coping_prof,
            closed_path=False,
            closed_profile=True,
            up_lock="+Z",
            mat_idx=mat_idx,
            miter_limit=miter_limit,
            cap_ends=True,
            z_base=sg["z_top"],
        )
    if merged_wrap_fp is not None:
        wrap_fp, wrap_z = merged_wrap_fp
        sweep_profile_along_path(
            bm,
            wrap_fp,
            coping_prof,
            closed_path=False,
            closed_profile=True,
            up_lock="+Z",
            mat_idx=mat_idx,
            miter_limit=miter_limit,
            cap_ends=True,
            z_base=wrap_z,
        )

    # Emit continuous solid vertical return coping flashing saddle at EVERY parapet height step!
    emitted_steps: list[dict[str, Any]] = []
    flash_proj = max(0.020, float(step_flash_proj))
    for st in steps:
        s_step = st["s"]
        if any(ca + 1e-4 < s_step < cb - 1e-4 for ca, cb in cuts):
            continue
        po = st["p_out"]
        nrm = st["normal_out"]
        tang = st["tangent"]
        high_dir = st["high_dir"]
        z_low = st["z_low"]
        z_high = st["z_high"]

        # Local orthonormal right-handed frame at step:
        #   local +X = t_into_high (from low side into high parapet masonry)
        #   local +Y = outward wall normal (or right-handed cross so det == +1)
        #   local +Z = +Z world
        t_into = Vector((tang.x * high_dir, tang.y * high_dir, 0.0)).normalized()
        n3 = Vector((nrm.x, nrm.y, 0.0)).normalized()
        z3 = Vector((0.0, 0.0, 1.0))
        # Ensure right-handed basis (if t_into x n3 points -Z, flip sign of local Y coordinate)
        y_basis = z3.cross(t_into).normalized()
        n_sign = 1.0 if y_basis.dot(n3) >= 0.0 else -1.0

        # Span across wall thickness + 3 mm proud over horizontal coping skirts (zero coplanar ZF!)
        y_a = n_sign * (-wt - d_in - 0.003)
        y_b = n_sign * (d_out + 0.003)
        y_lo, y_hi = min(y_a, y_b), max(y_a, y_b)

        # Vertical return flashing spans from lower coping skirt cleanly up to upper coping crown!
        z_lo = z_low - s_drop + 0.004
        z_hi = z_high + c_h + 0.003
        # Along wall: projects `flash_proj` onto low side (wrapping lower coping end) and embeds 16 mm into high side
        x_lo = -flash_proj
        x_hi = 0.016

        bm_st = bmesh.new()
        quadflow.add_box_bounds(
            bm_st, x_lo, x_hi, y_lo, y_hi, z_lo, z_hi, mat_idx=mat_idx, bevel=0.004
        )
        rot_m = Matrix((
            (t_into.x, y_basis.x, 0.0, po.x),
            (t_into.y, y_basis.y, 0.0, po.y),
            (0.0,      0.0,       1.0, 0.0),
            (0.0,      0.0,       0.0, 1.0),
        ))
        bmesh.ops.transform(bm_st, matrix=rot_m, verts=list(bm_st.verts))
        quadflow.ensure_all_islands_outward(bm_st)
        vmap = {v: bm.verts.new(v.co) for v in bm_st.verts}
        dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
        src_uv = bm_st.loops.layers.uv.get("UVMap")
        for f in bm_st.faces:
            nf = bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = f.material_index
            if src_uv is not None:
                for slp, dlp in zip(f.loops, nf.loops):
                    dlp[dst_uv].uv = slp[src_uv].uv.copy()
        bm_st.free()
        emitted_steps.append(
            {
                "s": round(s_step, 4),
                "z_low": round(z_low, 4),
                "z_high": round(z_high, 4),
                "p_out": [round(po.x, 4), round(po.y, 4)],
                "has_vertical_flashing": True,
            }
        )

    return {"runs": runs, "steps": emitted_steps, "step_count": len(emitted_steps)}


def build_parapet_coping(
    col: bpy.types.Collection,
    wall_builder: WallShellBuilder,
    name: str = "Parapet_Coping",
    *,
    drip_out: float = 0.044,
    drip_in: float = 0.042,
    skirt_drop: float = 0.024,
    cap_height: float = 0.076,
    step_flash_proj: float = 0.032,
    mat: bpy.types.Material | None = None,
    exclude_s_ranges: Sequence[tuple[float, float]] | None = None,
    miter_limit: float = 4.0,
    asset_set: str = "architecture_trim",
) -> tuple[bpy.types.Object, dict[str, Any]]:
    """Create a finalized tagged parapet coping object (`vf_arch_role='parapet_coping'`) with
    automatic vertical return flashing caps across every parapet height step."""
    bm = bmesh.new()
    info = build_parapet_coping_bmesh(
        bm,
        wall_builder,
        drip_out=drip_out,
        drip_in=drip_in,
        skirt_drop=skirt_drop,
        cap_height=cap_height,
        step_flash_proj=step_flash_proj,
        mat_idx=0,
        exclude_s_ranges=exclude_s_ranges,
        miter_limit=miter_limit,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=[mat] if mat is not None else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        asset_set=asset_set,
    )
    ob["vf_arch_role"] = "parapet_coping"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_parapet_step_count"] = int(info["step_count"])
    ob["vf_parapet_steps_json"] = json.dumps(info["steps"])
    return ob, info


def add_plinth(
    col: bpy.types.Collection,
    source: WallShellBuilder | Footprint2D,
    name: str = "Base_Plinth",
    *,
    ground_z: float = 0.0,
    height: float = 0.36,
    projection: float = 0.055,
    embed_wall: float = 0.020,
    embed_below: float = 0.0,
    top_bevel: float = 0.014,
    mat: bpy.types.Material | None = None,
    s0: float | None = None,
    s1: float | None = None,
    wall_id: str | int | None = None,
    openings: Sequence[Any] | None = None,
    exclusion_zones: Sequence[Any] | None = None,
    margin: float = 0.025,
    asset_set: str = "architecture_trim",
) -> bpy.types.Object:
    """Create a flush-grounded base plinth object anchored strictly at `min_z == ground_z - embed_below`.

    Never floats above ground/sidewalk (square vertical base with top water-table bevel only),
    automatically segments & caps cleanly around doors/bays, and tags `vf_arch_role='plinth'` + `vf_ground_z`.
    """
    bm = bmesh.new()
    gz = float(ground_z)
    eb = max(0.0, float(embed_below))
    h_eff = max(0.05, float(height)) + eb
    z_start = gz - eb
    proj = max(0.012, float(projection))
    bev = min(max(0.004, float(top_bevel)), h_eff * 0.25, proj * 0.5)
    ew = max(0.005, float(embed_wall))
    plinth_prof = [
        (-ew, 0.003),
        (0.002, 0.003),
        (0.002, 0.0),
        (proj, 0.0),
        (proj, h_eff - bev),
        (proj - bev, h_eff),
        (-ew, h_eff),
    ]

    if isinstance(source, WallShellBuilder):
        source.add_plinth(
            bm,
            ground_z=gz,
            height=height,
            projection=proj,
            embed_wall=embed_wall,
            embed_below=eb,
            top_bevel=top_bevel,
            mat_idx=0,
            s0=s0,
            s1=s1,
            wall_id=wall_id,
            openings=openings,
            exclusion_zones=exclusion_zones,
            margin=margin,
        )
    else:
        sweep_profile_along_path(
            bm,
            source,
            plinth_prof,
            closed_path=source.closed,
            closed_profile=True,
            up_lock="+Z",
            mat_idx=0,
            cap_ends=True,
            z_base=z_start,
            openings=openings,
            exclusion_zones=exclusion_zones,
            clearance_margin=margin,
        )

    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=[mat] if mat is not None else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        asset_set=asset_set,
    )
    ob["vf_arch_role"] = "plinth"
    ob["vf_ground_z"] = gz
    ob["vf_plinth_projection"] = proj
    ob["vf_plinth_top_z"] = gz + float(height)
    ob["vf_detail_class"] = "arch_shell"
    return ob


def add_facade_pilasters_bmesh(
    bm: bmesh.types.BMesh,
    wall_builder: WallShellBuilder,
    wall_id: str | int | None,
    s_positions: Sequence[float],
    *,
    width: float = 0.28,
    projection: float = 0.085,
    z_top: float,
    ground_z: float = 0.0,
    plinth_top_z: float | None = None,
    plinth_proj: float | None = None,
    seat_mode: str = "auto",
    capital_h: float = 0.0,
    capital_proj: float | None = None,
    mat_idx: int = 0,
    mat_pedestal: int | None = None,
    bevel: float = 0.006,
) -> list[dict[str, Any]]:
    """Build facade pilasters into `bm` with GUARANTEED full underside support (zero floating cantilevers!).

    Structural seating rule:
      - If `seat_mode != "ground"` AND `plinth_top_z is not None` AND `plinth_proj >= projection + 0.012`:
        Pilaster seats cleanly onto the plinth water-table (`z_bot = plinth_top_z - 0.008`), with the
        plinth projecting >= 12 mm past the pilaster face (full underside support, zero cantilever!).
      - Otherwise (no plinth, `seat_mode="ground"`, or plinth thinner than `projection + 0.012`):
        Automatically emits a grounded wrapped plinth pedestal extending down to `ground_z`
        (`min_z == ground_z`) with projection `>= projection + 0.014 m` (or full-height shaft to `ground_z`),
        making cantilevered floating pilaster bottoms structurally impossible!
    """
    w = max(0.06, float(width))
    proj = max(0.018, float(projection))
    gz = float(ground_z)
    zt = float(z_top)
    m_ped = mat_idx if mat_pedestal is None else int(mat_pedestal)
    mode_low = str(seat_mode).strip().lower()

    plinth_supports = (
        mode_low != "ground"
        and plinth_top_z is not None
        and plinth_proj is not None
        and float(plinth_proj) >= proj + 0.012
    )

    records: list[dict[str, Any]] = []
    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")

    for s_val in s_positions:
        if wall_id is not None and wall_id != "perimeter":
            seg = wall_builder.footprint.get_segment(wall_id)
            gs = seg["s_start"] + float(s_val)
        else:
            gs = float(s_val)
        po, _pi, tang, nrm = wall_builder._sample_pair_at_s(gs)
        n3 = Vector((nrm.x, nrm.y, 0.0)).normalized()
        z3 = Vector((0.0, 0.0, 1.0))
        x_dir = n3.cross(z3).normalized()
        yaw = math.atan2(x_dir.y, x_dir.x)
        xf = Matrix.Translation(Vector((po.x, po.y, 0.0))) @ Matrix.Rotation(yaw, 4, "Z")

        bm_p = bmesh.new()
        hw = 0.5 * w
        embed_wall = 0.024

        if plinth_supports:
            # Fully supported on wide plinth/water-table (`plinth_proj >= proj + 12 mm`)
            z_shaft_bot = float(plinth_top_z) - 0.008
            eff_mode = "plinth_supported"
        elif plinth_top_z is not None and float(plinth_top_z) > gz + 0.06:
            # Thinner plinth -> emit a grounded wrapped plinth pedestal supporting the pilaster all the way to `ground_z`!
            ped_h = float(plinth_top_z) - gz
            ped_proj = max(proj + 0.016, float(plinth_proj or 0.0) + 0.016)
            ped_hw = hw + 0.022
            # Square flush bottom at `gz` (embed 1.5 mm below gz when wrapping a plinth so pedestal underside
            # never coplanarly z-fights with plinth or wall bottom caps, while remaining within 2 mm ground tol!)
            # Top sits 4 mm above plinth_top_z (buried cleanly inside cap collar) -> 0 coplanar top ZF with plinth!
            ped_z0 = (gz - 0.0015) if (plinth_proj is not None and float(plinth_proj) > 0.0) else gz
            quadflow.add_box_bounds(
                bm_p, -ped_hw, ped_hw, -embed_wall, ped_proj, ped_z0, gz + ped_h + 0.004, mat_idx=m_ped, bevel=0.0
            )
            # Clean chamfered pedestal cap collar
            quadflow.add_box_bounds(
                bm_p, -(ped_hw - 0.006), ped_hw - 0.006, -embed_wall + 0.004, ped_proj - 0.004,
                gz + ped_h - 0.010, gz + ped_h + 0.018, mat_idx=m_ped, bevel=0.004,
            )
            z_shaft_bot = gz + ped_h + 0.006
            eff_mode = "wrapped_pedestal"
        else:
            # Direct full-height grounded pilaster seated flush at `ground_z`
            z_shaft_bot = gz
            eff_mode = "ground_flush"

        z_shaft_top = zt - (max(0.0, float(capital_h)) if capital_h > 1e-4 else 0.0)
        if z_shaft_top > z_shaft_bot + 0.04:
            # Keep bottom square if resting directly on ground_z, beveled shaft above
            shaft_bev = 0.0 if eff_mode == "ground_flush" else max(0.0, float(bevel))
            quadflow.add_box_bounds(
                bm_p, -hw, hw, -embed_wall, proj, z_shaft_bot, z_shaft_top + (0.008 if capital_h > 1e-4 else 0.0),
                mat_idx=mat_idx, bevel=shaft_bev,
            )

        if capital_h > 1e-4:
            c_proj = float(capital_proj) if capital_proj is not None else (proj + 0.018)
            c_hw = hw + 0.024
            quadflow.add_box_bounds(
                bm_p, -c_hw, c_hw, -embed_wall, c_proj, z_shaft_top, zt, mat_idx=mat_idx, bevel=max(0.003, float(bevel)),
            )

        bmesh.ops.transform(bm_p, matrix=xf, verts=list(bm_p.verts))
        quadflow.ensure_all_islands_outward(bm_p)
        vmap = {v: bm.verts.new(v.co) for v in bm_p.verts}
        src_uv = bm_p.loops.layers.uv.get("UVMap")
        for f in bm_p.faces:
            nf = bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = f.material_index
            if src_uv is not None:
                for slp, dlp in zip(f.loops, nf.loops):
                    dlp[dst_uv].uv = slp[src_uv].uv.copy()
        zs_p = [v.co.z for v in bm_p.verts]
        bm_p.free()

        records.append(
            {
                "s": float(gs),
                "origin": [round(po.x, 4), round(po.y, 4)],
                "seat_mode": eff_mode,
                "min_z": round(min(zs_p), 5),
                "max_z": round(max(zs_p), 5),
                "projection": proj,
            }
        )
    return records


def add_facade_pilasters(
    col: bpy.types.Collection,
    wall_builder: WallShellBuilder,
    wall_id: str | int | None,
    s_positions: Sequence[float],
    name: str = "Facade_Pilasters",
    *,
    width: float = 0.28,
    projection: float = 0.085,
    z_top: float,
    ground_z: float = 0.0,
    plinth_top_z: float | None = None,
    plinth_proj: float | None = None,
    seat_mode: str = "auto",
    capital_h: float = 0.0,
    capital_proj: float | None = None,
    mats: Sequence[bpy.types.Material | None] | None = None,
    bevel: float = 0.006,
    asset_set: str = "architecture_trim",
) -> tuple[bpy.types.Object, list[dict[str, Any]]]:
    """Create a finalized tagged facade pilasters object (`vf_arch_role='pilaster'`) with guaranteed structural seating."""
    bm = bmesh.new()
    m_list = list(mats) if mats else None
    mat_ped = 1 if (m_list and len(m_list) > 1) else 0
    recs = add_facade_pilasters_bmesh(
        bm,
        wall_builder,
        wall_id,
        s_positions,
        width=width,
        projection=projection,
        z_top=z_top,
        ground_z=ground_z,
        plinth_top_z=plinth_top_z,
        plinth_proj=plinth_proj,
        seat_mode=seat_mode,
        capital_h=capital_h,
        capital_proj=capital_proj,
        mat_idx=0,
        mat_pedestal=mat_ped,
        bevel=bevel,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=m_list,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        asset_set=asset_set,
    )
    ob["vf_arch_role"] = "pilaster"
    ob["vf_ground_z"] = float(ground_z)
    ob["vf_pilaster_projection"] = float(projection)
    ob["vf_pilaster_seat_mode"] = recs[0]["seat_mode"] if recs else str(seat_mode)
    ob["vf_detail_class"] = "secondary_prop"
    return ob, recs


def _add_pierced_deck_bay(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    cx: float,
    cy: float,
    r_hole: float,
    *,
    n_ring: int = 32,
    mat_outer: int = 0,
    mat_well: int = 1,
    omit_left: bool = False,
    omit_right: bool = False,
) -> list[bmesh.types.BMFace]:
    """Build ONE watertight all-quad rectangular deck section with a true hollow circular fan opening."""
    m = max(4, int(round(max(16, int(n_ring)) / 4.0)))
    n_r = 4 * m
    bw = x1 - x0
    bd = y1 - y0

    # Outer rectangular perimeter points in CCW order: Bottom (L->R), Right (B->T), Top (R->L), Left (T->B)
    outer_xy: list[tuple[float, float]] = []
    for k in range(m):
        outer_xy.append((x0 + (k / m) * bw, y0))
    for k in range(m):
        outer_xy.append((x1, y0 + (k / m) * bd))
    for k in range(m):
        outer_xy.append((x1 - (k / m) * bw, y1))
    for k in range(m):
        outer_xy.append((x0, y1 - (k / m) * bd))

    # Inner circular hole points matched by polar angle from (cx, cy) -> twist-free radial quads!
    inner_xy: list[tuple[float, float]] = []
    for ox, oy in outer_xy:
        ang = math.atan2(oy - cy, ox - cx)
        inner_xy.append((cx + r_hole * math.cos(ang), cy + r_hole * math.sin(ang)))

    vo_b = [bm.verts.new((x, y, z0)) for x, y in outer_xy]
    vo_t = [bm.verts.new((x, y, z1)) for x, y in outer_xy]
    vi_b = [bm.verts.new((x, y, z0)) for x, y in inner_xy]
    vi_t = [bm.verts.new((x, y, z1)) for x, y in inner_xy]

    faces: list[bmesh.types.BMFace] = []
    for k in range(n_r):
        kn = (k + 1) % n_r
        # Top annular deck (+Z) & bottom annular underside (-Z)
        ft = bm.faces.new((vo_t[k], vo_t[kn], vi_t[kn], vi_t[k]))
        ft.material_index = mat_outer
        faces.append(ft)
        fb = bm.faces.new((vi_b[k], vi_b[kn], vo_b[kn], vo_b[k]))
        fb.material_index = mat_outer
        faces.append(fb)
        # Inner circular well wall (facing inward toward fan axis)
        fw = bm.faces.new((vi_t[k], vi_t[kn], vi_b[kn], vi_b[k]))
        fw.material_index = mat_well
        faces.append(fw)
        # Outer vertical cabinet sides (omit shared seam between adjacent bays so welded deck is 1 manifold!)
        side_idx = k // m  # 0=bottom(-Y), 1=right(+X), 2=top(+Y), 3=left(-X)
        if (side_idx == 1 and omit_right) or (side_idx == 3 and omit_left):
            continue
        fs = bm.faces.new((vo_b[k], vo_b[kn], vo_t[kn], vo_t[k]))
        fs.material_index = mat_outer
        faces.append(fs)
    return faces


def add_rooftop_hvac_bmesh(
    bm: bmesh.types.BMesh,
    location: Sequence[float] = (0.0, 0.0, 0.0),
    *,
    width: float = 1.44,
    depth: float = 0.98,
    height: float = 0.92,
    fan_count: int = 2,
    yaw_rad: float = 0.0,
    detail_tier: str | dict[str, Any] = "standard",
    mat_cabinet: int = 0,
    mat_dark: int = 1,
    mat_blade: int = 2,
) -> dict[str, Any]:
    """Build a watertight zero-Z-fighting parametric rooftop HVAC condenser unit into `bm`.

    Engineering guarantees:
      - Flush grounded steel curb/skids at `local z == 0.000` (`min_z == location.z`).
      - True hollow top fan openings with radial shroud wall thickness `>= 16 mm (>= 12 mm)`
        and recessed condenser well floor (ZERO overlapping/coplanar cylinders!).
      - Separate central fan motor hub with large radial clearance (`>= 120 mm >> 5 mm`),
        5 pitched 3D axial fan blades, concentric wire guard rings + cross struts, and side coil louvers.
    """
    tier = detail.resolve_detail_tier(detail_tier)
    cyl_segs = max(16, int(tier.hero_segs))
    # Round ring segments to multiple of 4 for exact bay deck welding
    ring_segs = max(16, int(round(cyl_segs / 4.0)) * 4)
    minor_segs = max(6, int(tier.tube_segs) // 2)
    is_low = cyl_segs <= 16
    is_std = cyl_segs <= 24
    guard_major = 14 if is_low else min(20, cyl_segs)
    guard_minor = 6
    motor_segs = 12 if is_low else min(20, cyl_segs)

    L = max(0.70, float(width))
    W = max(0.62, float(depth))
    H = max(0.55, float(height))
    nf = max(1, min(3, int(fan_count)))

    curb_h = 0.080
    well_depth = min(0.18, max(0.12, H * 0.20))
    shroud_h = 0.048
    h_deck = H - shroud_h
    h_well_floor = h_deck - well_depth

    bm_loc = bmesh.new()

    # 1. Grounded galvanized steel mounting curb skids (flush at local z = 0.000, multi-segment quad flow for balanced density!)
    skid_w = 0.085
    skid_len = L + 0.050
    skid_segs_x = 4 if is_low else (6 if is_std else 8)
    for sy in (-1.0, 1.0):
        yc = sy * (0.5 * W - 0.5 * skid_w - 0.025)
        quadflow.add_quad_grid_box(
            bm_loc,
            (0.0, yc, 0.5 * curb_h),
            (skid_len, skid_w, curb_h),
            segs=(skid_segs_x, 1, 1),
            radius=0.0,
            mat_idx=mat_dark,
        )
    # Recessed transverse curb tie channels (inset 8 mm from skid top & bottom -> 0 ZF!)
    for tx in (-0.38 * L, 0.38 * L):
        quadflow.add_box_bounds(
            bm_loc, tx - 0.032, tx + 0.032, -(0.5 * W - skid_w - 0.020), 0.5 * W - skid_w - 0.020,
            0.012, curb_h - 0.008, mat_idx=mat_dark, bevel=(0.0 if is_low else 0.002), bevel_segments=1,
        )

    # 2. Lower solid condenser cabinet body (z = curb_h - 0.004 .. h_well_floor) with beveled panel-seam quad grid
    #    so cabinet island density stays well-balanced with fan shrouds & hubs (`intra_mesh_spread < 10x` across all tiers!)
    cab_z0 = curb_h - 0.004
    cab_h = max(0.08, h_well_floor - cab_z0)
    cab_segs = (4, 3, 2) if is_low else ((8, 5, 4) if is_std else (10, 7, 5))
    quadflow.add_quad_grid_box(
        bm_loc,
        (0.0, 0.0, cab_z0 + 0.5 * cab_h),
        (L, W, cab_h),
        segs=cab_segs,
        radius=0.006,
        mat_idx=mat_cabinet,
    )

    # 3. Upper pierced top deck collar with TRUE hollow circular fan wells (`h_well_floor + 0.003 .. h_deck`)
    #    Stepped 3 mm above lower cabinet top (`h_well_floor`) with slight 2 mm perimeter inset -> ZERO coplanar faces!
    bay_w = L / nf
    r_well = min(0.285, bay_w * 0.39, W * 0.34)
    shroud_t = max(0.018, r_well * 0.075)  # >= 18 mm radial wall thickness (>= 12 mm requirement!)
    deck_x0, deck_x1 = -0.5 * L - 0.012, 0.5 * L + 0.012
    deck_y0, deck_y1 = -0.5 * W - 0.012, 0.5 * W + 0.012
    deck_bay_w = (deck_x1 - deck_x0) / nf
    deck_faces: list[bmesh.types.BMFace] = []

    fan_centers: list[float] = []
    for fi in range(nf):
        bx0 = deck_x0 + fi * deck_bay_w
        bx1 = bx0 + deck_bay_w
        fx = 0.5 * (bx0 + bx1)
        fan_centers.append(fx)
        deck_faces.extend(
            _add_pierced_deck_bay(
                bm_loc,
                bx0, bx1, deck_y0, deck_y1,
                h_well_floor + 0.003, h_deck,
                fx, 0.0, r_well,
                n_ring=ring_segs,
                mat_outer=mat_cabinet,
                mat_well=mat_dark,
                omit_left=(fi > 0),
                omit_right=(fi < nf - 1),
            )
        )
    # Weld shared bay seam vertices cleanly into ONE watertight pierced top deck manifold
    deck_verts = list({v for f in deck_faces for v in f.verts})
    bmesh.ops.remove_doubles(bm_loc, verts=deck_verts, dist=1e-5)

    # 4. Per-fan recessed dark well floor, raised hollow shroud collar, motor hub, spider arms, twisted blades & wire guard
    r_motor = min(0.068, r_well * 0.26)
    radial_clearance = r_well - r_motor
    for fx in fan_centers:
        # Dark circular condenser well floor disc (embeds 15 mm beyond r_well under pierced deck collar -> 0 cylindrical ZF!)
        quadflow.add_cylinder(
            bm_loc,
            (fx, 0.0, h_well_floor - 0.006),
            (fx, 0.0, h_well_floor + 0.008),
            r_well + 0.015,
            r_well + 0.015,
            segs=ring_segs,
            mat_idx=mat_dark,
        )
        # Raised hollow circular shroud collar ring (`r_inner = r_well + 0.003` stepped back from well wall -> 0 ZF!)
        quadflow.add_revolved_ring(
            bm_loc,
            (fx, 0.0, h_deck + 0.5 * shroud_h - 0.002),
            r_inner=r_well + 0.003,
            r_outer=r_well + 0.003 + shroud_t,
            height=shroud_h + 0.004,
            segs=ring_segs,
            bevel=0.004,
            mat_idx=mat_dark,
        )
        # Separate central cylindrical fan motor hub (revolved stepped body seated on well floor)
        z_mot_bot = h_well_floor + 0.004
        z_mot_top = h_deck - 0.024
        mot_prof = [
            (0.0, z_mot_bot),
            (r_motor * 1.06, z_mot_bot),
            (r_motor, z_mot_bot + 0.020),
            (r_motor, z_mot_top - 0.012),
            (r_motor * 0.36, z_mot_top),
            (r_motor * 0.36, z_mot_top + 0.016),
            (0.0, z_mot_top + 0.016),
        ]
        quadflow.add_revolved_profile(
            bm_loc, mot_prof, segs=motor_segs, center=(fx, 0.0, 0.0), mat_idx=mat_dark, cap_poles=False
        )
        # 4 motor mount spider arms anchoring motor housing to well floor / perimeter
        for k in range(4):
            ang = math.radians(45.0 + k * 90.0)
            p0 = (fx + r_motor * 0.85 * math.cos(ang), r_motor * 0.85 * math.sin(ang), z_mot_bot + 0.018)
            p1 = (fx + (r_well - 0.008) * math.cos(ang), (r_well - 0.008) * math.sin(ang), z_mot_bot + 0.018)
            quadflow.add_cylinder(bm_loc, p0, p1, 0.007, 0.007, segs=max(8, minor_segs), mat_idx=mat_dark)

        # 5 pitched 3D axial condenser fan blades (`>= 18 mm` tip clearance from well wall, `>= 36 mm` below guard!)
        z_blade = h_deck - 0.056
        r_tip = r_well - 0.018
        blade_len = max(0.06, r_tip - (r_motor - 0.006))
        blade_w = min(0.088, blade_len * 0.44)
        for bi in range(5):
            ang = bi * (math.tau / 5.0)
            r_mid = (r_motor - 0.006) + 0.5 * blade_len
            # Build blade in local space along +X, pitched 28 deg around +X, then rotated around Z by `ang`
            bm_bl = bmesh.new()
            quadflow.add_box_bounds(
                bm_bl,
                -0.5 * blade_len, 0.5 * blade_len,
                -0.5 * blade_w, 0.5 * blade_w,
                -0.0035, 0.0035,
                mat_idx=mat_blade,
                bevel=(0.0 if is_low else 0.0015),
                bevel_segments=1,
            )
            xf_bl = (
                Matrix.Translation((fx, 0.0, z_blade))
                @ Matrix.Rotation(ang, 4, "Z")
                @ Matrix.Translation((r_mid, 0.0, 0.0))
                @ Matrix.Rotation(math.radians(28.0), 4, "X")
            )
            bmesh.ops.transform(bm_bl, matrix=xf_bl, verts=list(bm_bl.verts))
            vmap_b = {v: bm_loc.verts.new(v.co) for v in bm_bl.verts}
            for f in bm_bl.faces:
                nf_b = bm_loc.faces.new([vmap_b[v] for v in f.verts])
                nf_b.material_index = f.material_index
            bm_bl.free()

        # Concentric wire safety guard rings + stepped radial support cross-bars (ZERO coplanar overlap!)
        z_guard = h_deck + shroud_h - 0.010
        for frac_r in (0.34, 0.60, 0.84):
            rr = r_well * frac_r
            quadflow.add_torus_ring(
                bm_loc, (fx, 0.0, z_guard), rr, 0.0045, major_segs=guard_major, minor_segs=guard_minor, mat_idx=mat_dark
            )
        # 2 perpendicular guard crossbars seated 6 mm below concentric wire rings, embedding cleanly into shroud wall
        z_bar = z_guard - 0.006
        bar_span = r_well + 0.010
        quadflow.add_cylinder(
            bm_loc, (fx - bar_span, 0.0, z_bar), (fx + bar_span, 0.0, z_bar),
            0.0045, 0.0045, segs=guard_minor, mat_idx=mat_dark,
        )
        quadflow.add_cylinder(
            bm_loc, (fx, -bar_span, z_bar - 0.005), (fx, bar_span, z_bar - 0.005),
            0.0045, 0.0045, segs=guard_minor, mat_idx=mat_dark,
        )

    # 5. Side condenser coil intake louver banks (front & back walls) + service access panel & disconnect box
    louver_z0 = curb_h + 0.08
    louver_z1 = h_well_floor - 0.07
    louver_span_x = L - 0.24
    n_louvers = max(4, int(round((louver_z1 - louver_z0) / 0.075)))
    for sy in (-1.0, 1.0):
        y_wall = sy * (0.5 * W)
        # Perimeter louver frame rails embedded 6 mm inward into cabinet wall (ZERO coplanar wall ZF!)
        for sx in (-1.0, 1.0):
            lx = sx * (0.5 * louver_span_x)
            quadflow.add_box_bounds(
                bm_loc, lx - 0.018, lx + 0.018,
                y_wall + (-0.006 if sy > 0 else -0.022), y_wall + (0.022 if sy > 0 else 0.006),
                louver_z0 - 0.016, louver_z1 + 0.016, mat_idx=mat_dark,
                bevel=(0.0 if is_low else 0.002), bevel_segments=1,
            )
        for li in range(n_louvers):
            lz = louver_z0 + ((li + 0.5) / n_louvers) * (louver_z1 - louver_z0)
            quadflow.add_box(
                bm_loc,
                (0.0, y_wall + sy * 0.014, lz),
                (louver_span_x - 0.020, 0.024, 0.010),
                mat_idx=mat_dark,
                rot_euler=(sy * math.radians(28.0), 0.0, 0.0),
                bevel=(0.0 if is_low else 0.0015),
                bevel_segments=1,
            )

    # Service access panel + electrical disconnect box on -X end wall (inset 2% W from panel +Y edge -> 0 coplanar ZF!)
    quadflow.add_box_bounds(
        bm_loc, -0.5 * L - 0.012, -0.5 * L + 0.006, -0.34 * W, 0.34 * W,
        curb_h + 0.07, h_well_floor - 0.06, mat_idx=mat_cabinet,
        bevel=(0.0 if is_low else 0.004), bevel_segments=1,
    )
    quadflow.add_box_bounds(
        bm_loc, -0.5 * L - 0.095, -0.5 * L + 0.004, 0.14 * W, 0.32 * W,
        curb_h + 0.22, curb_h + 0.48, mat_idx=mat_dark,
        bevel=(0.0 if is_low else 0.004), bevel_segments=1,
    )

    xf_w = Matrix.Translation(Vector(location)) @ Matrix.Rotation(float(yaw_rad), 4, "Z")
    bmesh.ops.transform(bm_loc, matrix=xf_w, verts=list(bm_loc.verts))
    quadflow.ensure_all_islands_outward(bm_loc)

    vmap_w = {v: bm.verts.new(v.co) for v in bm_loc.verts}
    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    src_uv = bm_loc.loops.layers.uv.get("UVMap")
    for f in bm_loc.faces:
        nf_w = bm.faces.new([vmap_w[v] for v in f.verts])
        nf_w.material_index = f.material_index
        if src_uv is not None:
            for slp, dlp in zip(f.loops, nf_w.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()
    zs_all = [v.co.z for v in bm_loc.verts]
    bm_loc.free()

    return {
        "fan_count": nf,
        "r_well": r_well,
        "shroud_thickness": shroud_t,
        "r_motor": r_motor,
        "radial_clearance": radial_clearance,
        "min_z": min(zs_all),
        "max_z": max(zs_all),
    }


def add_rooftop_hvac_unit(
    col: bpy.types.Collection,
    name: str,
    location: Sequence[float],
    *,
    width: float = 1.44,
    depth: float = 0.98,
    height: float = 0.92,
    fan_count: int = 2,
    ground_z: float | None = None,
    yaw_rad: float = 0.0,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    asset_set: str = "rooftop_hvac",
) -> bpy.types.Object:
    """Create a standalone zero-Z-fighting parametric rooftop HVAC unit (`vf_arch_role='rooftop_hvac'`)."""
    loc = Vector(location)
    gz = float(loc.z if ground_z is None else ground_z)
    loc.z = gz

    if isinstance(mats, dict):
        m_cab = mats.get("cabinet", mats.get("steel"))
        m_dark = mats.get("dark", mats.get("shroud", m_cab))
        m_blade = mats.get("blade", mats.get("metal", m_cab))
        mat_list = [m for m in (m_cab, m_dark, m_blade) if m is not None] or None
        i_cab = 0
        i_dark = 1 if (mat_list and len(mat_list) > 1) else 0
        i_blade = 2 if (mat_list and len(mat_list) > 2) else i_cab
    elif isinstance(mats, (list, tuple)):
        mat_list = [m for m in mats if m is not None] or None
        i_cab = 0
        i_dark = 1 if (mat_list and len(mat_list) > 1) else 0
        i_blade = 2 if (mat_list and len(mat_list) > 2) else i_cab
    elif mats is not None:
        mat_list = [mats]
        i_cab = i_dark = i_blade = 0
    else:
        mat_list = None
        i_cab = i_dark = i_blade = 0

    bm = bmesh.new()
    info = add_rooftop_hvac_bmesh(
        bm,
        location=loc,
        width=width,
        depth=depth,
        height=height,
        fan_count=fan_count,
        yaw_rad=yaw_rad,
        detail_tier=detail_tier,
        mat_cabinet=i_cab,
        mat_dark=i_dark,
        mat_blade=i_blade,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=mat_list,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        asset_set=asset_set,
    )
    ob["vf_arch_role"] = "rooftop_hvac"
    ob["vf_ground_z"] = gz
    ob["vf_hvac_fan_count"] = int(info["fan_count"])
    ob["vf_hvac_shroud_thickness"] = round(float(info["shroud_thickness"]), 5)
    ob["vf_hvac_motor_clearance"] = round(float(info["radial_clearance"]), 5)
    ob["vf_detail_class"] = "hero_prop"
    return ob


# ---------------------------------------------------------------------------
# finalize_hard_surface — Verified Blender 5.2/5.3 Bevel + Weighted Normal Stack
# ---------------------------------------------------------------------------

def finalize_hard_surface(
    ob: bpy.types.Object,
    bevel_width: float = 0.004,
    bevel_segs: int | None = None,
    sharp_angle_deg: float = 35.0,
    *,
    detail_tier: str | dict[str, Any] = "standard",
    triangulate: bool = True,
    weld_tol: float = 1e-5,
) -> bpy.types.Object:
    """Apply verified Blender 5.2/5.3 hard-surface stack: Bevel (`MITER_ARC`) -> Weighted Normal -> `FIXED` Triangulate."""
    if ob is None or ob.type != "MESH" or ob.data is None:
        return ob

    tier = detail.resolve_detail_tier(detail_tier)
    b_segs = int(bevel_segs) if bevel_segs is not None else int(tier.bevel_segs)
    sharp_rad = math.radians(float(sharp_angle_deg))

    core.ensure_object_mode()

    # Pre-clean bmesh (weld + outward signed volume)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    quadflow.ensure_all_islands_outward(bm)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()

    def _bake_modifiers() -> None:
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        new_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        old_me = ob.data
        old_name = old_me.name
        ob.modifiers.clear()
        ob.data = new_me
        if old_me.users == 0:
            bpy.data.meshes.remove(old_me)
        new_me.name = old_name
        new_me.update()

    def _repair_mesh_uvs_in_place(mesh_data: bpy.types.Mesh, margin: float = 0.001) -> None:
        """Clamp & repair any zero-area bevel UV triangles directly on `Mesh.uv_layers` (preserves split normals!)."""
        lo, hi = float(margin), 1.0 - float(margin)
        verts = mesh_data.vertices
        loops = mesh_data.loops
        for uv_layer in mesh_data.uv_layers:
            uv_data = uv_layer.data
            for uvd in uv_data:
                u = uvd.uv
                u.x = min(hi, max(lo, float(u.x)))
                u.y = min(hi, max(lo, float(u.y)))
            for poly in mesh_data.polygons:
                l_start = poly.loop_start
                l_total = poly.loop_total
                if l_total < 3:
                    continue
                u0 = uv_data[l_start].uv
                u1 = uv_data[l_start + 1].uv
                u2 = uv_data[l_start + 2].uv
                area2 = (u1.x - u0.x) * (u2.y - u0.y) - (u1.y - u0.y) * (u2.x - u0.x)
                if abs(area2) >= 1e-7:
                    continue
                # Re-project degenerate bevel face using local planar coordinates onto a clean non-zero patch
                nrm = poly.normal
                ax, ay, az = abs(nrm.x), abs(nrm.y), abs(nrm.z)
                proj = []
                for li in range(l_start, l_start + l_total):
                    co = verts[loops[li].vertex_index].co
                    if az >= ax and az >= ay:
                        proj.append((co.x, co.y))
                    elif ax >= ay and ax >= az:
                        proj.append((co.y, co.z))
                    else:
                        proj.append((co.x, co.z))
                min_px = min(p[0] for p in proj)
                max_px = max(p[0] for p in proj)
                min_py = min(p[1] for p in proj)
                max_py = max(p[1] for p in proj)
                span_p = max(max_px - min_px, max_py - min_py, 1e-5)
                base_u = min(hi - 0.008, max(lo + 0.002, u0.x))
                base_v = min(hi - 0.008, max(lo + 0.002, u0.y))
                patch = 0.006
                for idx_k, li in enumerate(range(l_start, l_start + l_total)):
                    px, py = proj[idx_k]
                    uv_data[li].uv = (
                        min(hi, max(lo, base_u + ((px - min_px) / span_p) * patch)),
                        min(hi, max(lo, base_v + ((py - min_py) / span_p) * patch)),
                    )
                # Final safety check if 3D face itself was thin-slivered along projection axis
                u0 = uv_data[l_start].uv
                u1 = uv_data[l_start + 1].uv
                u2 = uv_data[l_start + 2].uv
                if abs((u1.x - u0.x) * (u2.y - u0.y) - (u1.y - u0.y) * (u2.x - u0.x)) < 1e-7:
                    step = 0.002
                    uv_data[l_start].uv = (base_u, base_v)
                    uv_data[l_start + 1].uv = (min(hi, base_u + step), base_v)
                    uv_data[l_start + 2].uv = (base_u, min(hi, base_v + step))

    # Pass 1: Angle Bevel (`MITER_ARC`) baked so newly generated chamfer loops exist for sharp-angle tagging
    if bevel_width is not None and float(bevel_width) > 1e-6 and b_segs >= 1:
        mod_bev = ob.modifiers.new("VF_Bevel", "BEVEL")
        mod_bev.limit_method = "ANGLE"
        mod_bev.angle_limit = sharp_rad
        mod_bev.width = float(bevel_width)
        mod_bev.segments = b_segs
        mod_bev.miter_outer = "MITER_ARC"
        mod_bev.use_clamp_overlap = True
        mod_bev.harden_normals = False
        _bake_modifiers()

    # Smooth shading + angle sharp marking (Blender 5.2/5.3 alive API!)
    me = ob.data
    if len(me.polygons) > 0:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        try:
            me.set_sharp_from_angle(angle=sharp_rad)
        except AttributeError:
            pass
    me.update()

    # Pass 2: Weighted Normal (`FACE_AREA_WITH_ANGLE`) + optional `FIXED` Triangulate preserving split normals
    mod_wn = ob.modifiers.new("VF_WeightedNormal", "WEIGHTED_NORMAL")
    mod_wn.mode = "FACE_AREA_WITH_ANGLE"
    mod_wn.weight = 50
    mod_wn.keep_sharp = True

    if triangulate:
        mod_tri = ob.modifiers.new("VF_Triangulate", "TRIANGULATE")
        mod_tri.quad_method = "FIXED"
        mod_tri.ngon_method = "BEAUTY"
        if hasattr(mod_tri, "keep_custom_normals"):
            mod_tri.keep_custom_normals = True

    _bake_modifiers()
    if len(ob.data.uv_layers) > 0:
        _repair_mesh_uvs_in_place(ob.data)
        ob.data.update()
    return ob


__all__ = [
    "Footprint2D",
    "OpeningRecord",
    "WallShellBuilder",
    "add_breeze_block_screen",
    "add_facade_pilasters",
    "add_facade_pilasters_bmesh",
    "add_plinth",
    "add_rooftop_hvac_bmesh",
    "add_rooftop_hvac_unit",
    "add_wall_louver_vent",
    "add_wall_louver_vent_bmesh",
    "apply_clean_boolean",
    "build_parapet_coping",
    "build_parapet_coping_bmesh",
    "build_streetlight_fixture",
    "finalize_hard_surface",
    "sweep_profile_along_path",
]
