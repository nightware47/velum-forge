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
from dataclasses import dataclass, field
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


def _dedupe_sorted_ticks(vals: Sequence[float], tol: float = 1e-5) -> list[float]:
    """Return strictly increasing float coordinates with near-duplicates merged."""
    out: list[float] = []
    for v in sorted(float(x) for x in vals):
        if not out or (v - out[-1]) > tol:
            out.append(v)
    return out


def _emit_cell_grid_bmesh(
    bm: bmesh.types.BMesh,
    xs: Sequence[float],
    ys: Sequence[float],
    zs: Sequence[float],
    cell_mat: dict[tuple[int, int, int], int] | Callable[[int, int, int], int | None],
    *,
    transform_pt: Callable[[float, float, float], Sequence[float]] | None = None,
    vertex_pos: Callable[[int, int, int, float, float, float], Sequence[float]] | None = None,
    mat_map: Callable[[int, int, int, str, int], int] | None = None,
    uv_name: str = "UVMap",
    clean_coplanar_loops: bool = False,
    preserve_bay_boundaries: bool = True,
    max_quad_aspect: float = 8.0,
) -> tuple[list[bmesh.types.BMVert], list[bmesh.types.BMFace]]:
    """Emit a pure-quad shared-vertex 2-manifold solid from a 3D orthogonal/curvilinear cell grid.

    Creates ONE shared `v_grid[(ix, iy, iz)]` vertex dictionary lazily and emits outward-wound
    quads ONLY on `solid -> air/outside` boundaries — eliminating stacked-box seams, corner
    ledges, coplanar Z-fighting, and bevel corner notches across windows, curtain walls,
    door frames, louver vents, and stepped site pavement assemblies.

    Args:
        bm: Target BMesh.
        xs, ys, zs: Strictly increasing grid tick coordinates of lengths `nx+1`, `ny+1`, `nz+1`.
        cell_mat: Dict `(ix, iy, iz) -> mat_idx` (absent/`None`/`<0` = air) or callable
            `(ix, iy, iz) -> int | None`.
        transform_pt: Optional coordinate mapper `(x, y, z) -> (wx, wy, wz)` (e.g. curvilinear
            `(s, d, z)` mapping onto a curved `Footprint2D`).
        vertex_pos: Optional index-aware coordinate mapper `(ix, iy, iz, x, y, z) -> (wx, wy, wz)`
            for sheared shared-vertex grids (e.g. pitched louver blades welded into jambs).
        mat_map: Optional per-face material resolver `(ix, iy, iz, face_dir, base_mat) -> mat_idx`
            where `face_dir in ("-X", "+X", "-Y", "+Y", "-Z", "+Z")`.
        uv_name: UV layer name for planar UV assignment.
        clean_coplanar_loops: When True, collapse redundant interior coplanar grid loops via
            `quadflow.dissolve_redundant_coplanar_loops` after emitting the cell grid. Keep False
            (default) whenever caller will subsequently extrude specific indexed pad faces (e.g. door handles/hinges).

    Returns:
        `(created_verts, created_faces)`.
    """
    nx = len(xs) - 1
    ny = len(ys) - 1
    nz = len(zs) - 1
    if nx < 1 or ny < 1 or nz < 1:
        return [], []

    grid: dict[tuple[int, int, int], int] = {}
    if callable(cell_mat):
        for ix in range(nx):
            for iy in range(ny):
                for iz in range(nz):
                    m = cell_mat(ix, iy, iz)
                    if m is not None and int(m) >= 0:
                        grid[(ix, iy, iz)] = int(m)
    else:
        for key, m in cell_mat.items():
            if m is None or int(m) < 0:
                continue
            ix, iy, iz = int(key[0]), int(key[1]), int(key[2])
            if 0 <= ix < nx and 0 <= iy < ny and 0 <= iz < nz:
                grid[(ix, iy, iz)] = int(m)

    if not grid:
        return [], []

    use_scratch = bool(clean_coplanar_loops) and len(bm.faces) > 0
    bm_target = bmesh.new() if use_scratch else bm

    v_grid: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

    def _get_v(ix: int, iy: int, iz: int) -> bmesh.types.BMVert:
        key = (ix, iy, iz)
        v = v_grid.get(key)
        if v is None:
            x, y, z = float(xs[ix]), float(ys[iy]), float(zs[iz])
            if vertex_pos is not None:
                p = vertex_pos(ix, iy, iz, x, y, z)
                co = (float(p[0]), float(p[1]), float(p[2]))
            elif transform_pt is not None:
                p = transform_pt(x, y, z)
                co = (float(p[0]), float(p[1]), float(p[2]))
            else:
                co = (x, y, z)
            v = bm_target.verts.new(co)
            v_grid[key] = v
        return v

    created_faces: list[bmesh.types.BMFace] = []

    def _emit_quad(
        c0: tuple[int, int, int],
        c1: tuple[int, int, int],
        c2: tuple[int, int, int],
        c3: tuple[int, int, int],
        ix: int,
        iy: int,
        iz: int,
        fdir: str,
        base_m: int,
    ) -> None:
        m_out = int(mat_map(ix, iy, iz, fdir, base_m)) if mat_map is not None else base_m
        vs = (_get_v(*c0), _get_v(*c1), _get_v(*c2), _get_v(*c3))
        try:
            f = bm_target.faces.new(vs)
            f.material_index = m_out
            created_faces.append(f)
        except ValueError:
            pass

    for (ix, iy, iz), m_idx in grid.items():
        if (ix - 1, iy, iz) not in grid:
            _emit_quad(
                (ix, iy, iz), (ix, iy, iz + 1), (ix, iy + 1, iz + 1), (ix, iy + 1, iz),
                ix, iy, iz, "-X", m_idx,
            )
        if (ix + 1, iy, iz) not in grid:
            _emit_quad(
                (ix + 1, iy, iz), (ix + 1, iy + 1, iz), (ix + 1, iy + 1, iz + 1), (ix + 1, iy, iz + 1),
                ix, iy, iz, "+X", m_idx,
            )
        if (ix, iy - 1, iz) not in grid:
            _emit_quad(
                (ix, iy, iz), (ix + 1, iy, iz), (ix + 1, iy, iz + 1), (ix, iy, iz + 1),
                ix, iy, iz, "-Y", m_idx,
            )
        if (ix, iy + 1, iz) not in grid:
            _emit_quad(
                (ix + 1, iy + 1, iz), (ix, iy + 1, iz), (ix, iy + 1, iz + 1), (ix + 1, iy + 1, iz + 1),
                ix, iy, iz, "+Y", m_idx,
            )
        if (ix, iy, iz - 1) not in grid:
            _emit_quad(
                (ix, iy, iz), (ix, iy + 1, iz), (ix + 1, iy + 1, iz), (ix + 1, iy, iz),
                ix, iy, iz, "-Z", m_idx,
            )
        if (ix, iy, iz + 1) not in grid:
            _emit_quad(
                (ix, iy, iz + 1), (ix + 1, iy, iz + 1), (ix + 1, iy + 1, iz + 1), (ix, iy + 1, iz + 1),
                ix, iy, iz, "+Z", m_idx,
            )

    if created_faces:
        if quadflow._island_signed_volume(bm_target.verts, created_faces) < -1e-11:
            bmesh.ops.reverse_faces(bm_target, faces=created_faces)
        for f in created_faces:
            f.normal_update()
        quadflow._apply_uv_rect_to_faces(bm_target, created_faces, uv_name)

    if clean_coplanar_loops and len(bm_target.faces) > 1:
        quadflow.dissolve_redundant_coplanar_loops(
            bm_target,
            preserve_bay_boundaries=False,
            max_quad_aspect=max_quad_aspect,
            respect_uv_seams=False,
        )
        quadflow.subdivide_elongated_coplanar_quads(
            bm_target,
            max_quad_aspect=max_quad_aspect,
            uv_name=uv_name,
        )
        quadflow._apply_uv_rect_to_faces(bm_target, list(bm_target.faces), uv_name)
        if use_scratch:
            src_uv = bm_target.loops.layers.uv.get(uv_name)
            dst_uv = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.new(uv_name)
            vmap = {v: bm.verts.new(v.co.copy()) for v in bm_target.verts}
            out_faces: list[bmesh.types.BMFace] = []
            for f in bm_target.faces:
                try:
                    nf = bm.faces.new([vmap[v] for v in f.verts])
                except ValueError:
                    continue
                nf.material_index = f.material_index
                nf.smooth = f.smooth
                if src_uv is not None:
                    for slp, dlp in zip(f.loops, nf.loops):
                        dlp[dst_uv].uv = slp[src_uv].uv.copy()
                out_faces.append(nf)
            bm_target.free()
            return list(vmap.values()), out_faces
        return list(bm_target.verts), list(bm_target.faces)

    return list(v_grid.values()), created_faces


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
        detail_tier: str | dict[str, Any] | None = None,
        wall_ids: Sequence[str] | None = None,
    ) -> "Footprint2D":
        """Build a Footprint2D from corners `[(x, y, fillet_r), ...]` (or `(x, y)` / `(x, y, r, wall_id)`).

        Each corner with `fillet_r > 0` is replaced by an exact G1 tangent circular arc sharing
        exact endpoints with adjacent straight runs (zero stepped joints).
        """
        tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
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
        clean_topology: bool = True,
    ) -> list[bmesh.types.BMVert]:
        """Extrude ONE watertight manifold floor/ceiling/roof slab matching `self.offset(-inset)`.

        Handles arbitrary concave polygons, chamfered footprints, and curved Streamline Moderne corners
        cleanly with ZERO corner poke-throughs, ZERO Minecraft stair-stepping, ZERO radial starburst
        poles, and ZERO elongated sliver fans (`clean_topology=True`).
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
        if len(pts) < 3:
            raise ValueError("Inset footprint collapsed to fewer than 3 vertices.")

        # Pre-balance long straight perimeter spans on multi-edge/curved slabs so perimeter quads stay crisp
        if clean_topology and len(pts) >= 5:
            xs_s = [p[0] for p in pts]
            ys_s = [p[1] for p in pts]
            min_span = max(0.40, min(max(xs_s) - min(xs_s), max(ys_s) - min(ys_s)))
            max_edge = max(1.60, min(2.40, min_span / 4.2))
            bal_pts: list[tuple[float, float]] = []
            m_raw = len(pts)
            for i in range(m_raw):
                a = pts[i]
                b = pts[(i + 1) % m_raw]
                el = math.hypot(b[0] - a[0], b[1] - a[1])
                k_sub = max(1, int(math.ceil(el / max_edge)))
                for j in range(k_sub):
                    t = j / k_sub
                    bal_pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            pts = bal_pts

        n = len(pts)
        if clean_topology and n >= 4:
            cap_pts, cap_faces = _cap_polygon_2d_clean(pts)
        else:
            cap_pts = list(pts)
            poly_vecs = [Vector((x, y, 0.0)) for x, y in pts]
            cap_faces = []
            for i0, i1, i2 in tessellate_polygon([poly_vecs]):
                p0, p1, p2 = pts[i0], pts[i1], pts[i2]
                area2 = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
                if abs(area2) < 1e-11:
                    continue
                if area2 < 0.0:
                    i1, i2 = i2, i1
                cap_faces.append((i0, i1, i2))

        v_bot = [bm.verts.new((x, y, z_lo)) for x, y in cap_pts]
        v_top = [bm.verts.new((x, y, z_hi)) for x, y in cap_pts]

        created_faces: list[bmesh.types.BMFace] = []
        # Side quads along exact perimeter vertices `0 .. n-1` (CCW ring -> outward normal)
        for i in range(n):
            inext = (i + 1) % n
            f = bm.faces.new((v_bot[i], v_bot[inext], v_top[inext], v_top[i]))
            f.material_index = mat_side
            created_faces.append(f)

        # Clean low-valence quad + balanced-tri top & bottom caps (exact 0.0000 mm boundary match!)
        for f_idxs in cap_faces:
            try:
                ft = bm.faces.new(tuple(v_top[idx] for idx in f_idxs))
                ft.material_index = mat_top
                created_faces.append(ft)
            except ValueError:
                pass
            try:
                fb = bm.faces.new(tuple(v_bot[idx] for idx in reversed(f_idxs)))
                fb.material_index = mat_bot
                created_faces.append(fb)
            except ValueError:
                pass

        uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
        xs = [p[0] for p in cap_pts]
        ys = [p[1] for p in cap_pts]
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


def _cap_polygon_2d_clean(
    pts_ccw: Sequence[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[tuple[int, ...]]]:
    """Triangulate & quad-pair an arbitrary simple CCW 2D polygon (`0.0000 mm` exact boundary match)
    with ZERO radial starburst poles (`valence_cap <= 5`), ZERO micro-edge spirals, and ZERO `< 15 deg`
    or `AR > 8` sliver fans.

    Algorithm:
      1. Convex quad fast-path (`n == 4`) -> 1 pure quad.
      2. Concentric inward bisector collar(s) stepping dense curved-arc chords down `2:1` into a
         balanced inner polygon (eliminates flat curved-arc ear slivers completely!).
      3. Boundary-preserving inner triangulation (`tessellate_polygon`), interior grid Steiner points
         strictly clear of boundary edges, constrained Lawson Delaunay edge flips, and area-preserving
         interior Laplacian smoothing (`boundary 0..n-1` remains bit-exact!).
      4. Greedy convex quad pairing (`min_corner >= 32 deg`, `max_corner <= 148 deg`, `aspect <= 6.5`).
    """
    pts = [(float(p[0]), float(p[1])) for p in pts_ccw]
    n = len(pts)
    if n < 3:
        return pts, []
    if n == 3:
        return pts, [(0, 1, 2)]

    def _cross2(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    if n == 4:
        if all(_cross2(pts[k], pts[(k + 1) % 4], pts[(k + 2) % 4]) > 1e-10 for k in range(4)):
            return pts, [(0, 1, 2, 3)]

    def _tri_quality(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float]) -> tuple[float, float]:
        e0 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        e1 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        e2 = math.hypot(p0[0] - p2[0], p0[1] - p2[1])
        area2 = abs(_cross2(p0, p1, p2))
        max_e = max(e0, e1, e2)
        if area2 < 1e-12 or min(e0, e1, e2) < 1e-9:
            return 0.0, 1e9
        h_perp = area2 / max_e
        aspect = max_e / max(h_perp, 1e-12)
        ang0 = math.degrees(math.acos(max(-1.0, min(1.0, (e0 * e0 + e2 * e2 - e1 * e1) / max(2.0 * e0 * e2, 1e-12)))))
        ang1 = math.degrees(math.acos(max(-1.0, min(1.0, (e0 * e0 + e1 * e1 - e2 * e2) / max(2.0 * e0 * e1, 1e-12)))))
        ang2 = max(0.0, 180.0 - ang0 - ang1)
        return min(ang0, ang1, ang2), aspect

    def _dist_to_ring(px: float, py: float, ring_pts: Sequence[tuple[float, float]]) -> float:
        best = float("inf")
        mr = len(ring_pts)
        for i in range(mr):
            ax, ay = ring_pts[i]
            bx, by = ring_pts[(i + 1) % mr]
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = 0.0 if l2 < 1e-14 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
            d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d < best:
                best = d
        return best

    def _offset_inward_safe(ring_pts: Sequence[tuple[float, float]], d: float) -> list[tuple[float, float]] | None:
        mr = len(ring_pts)
        en: list[tuple[float, float]] = []
        for i in range(mr):
            a, b = ring_pts[i], ring_pts[(i + 1) % mr]
            dx, dy = b[0] - a[0], b[1] - a[1]
            el = math.hypot(dx, dy)
            if el < 1e-9:
                return None
            en.append((-dy / el, dx / el))
        out: list[tuple[float, float]] = []
        for i in range(mr):
            n0, n1 = en[(i - 1) % mr], en[i]
            bx, by = n0[0] + n1[0], n0[1] + n1[1]
            bl = math.hypot(bx, by)
            if bl < 1e-6:
                out.append((ring_pts[i][0] + n1[0] * d, ring_pts[i][1] + n1[1] * d))
            else:
                bx /= bl
                by /= bl
                sc = 1.0 / max(0.40, bx * n0[0] + by * n0[1])
                out.append((ring_pts[i][0] + bx * d * sc, ring_pts[i][1] + by * d * sc))
        # Verify strictly positive CCW area and non-self-folding edges
        area_old = _signed_area_2d(ring_pts)
        area_new = _signed_area_2d(out)
        if area_new <= 0.12 * max(area_old, 1e-8):
            return None
        for i in range(mr):
            inxt = (i + 1) % mr
            oa, ob = ring_pts[i], ring_pts[inxt]
            na, nb = out[i], out[inxt]
            el_old = math.hypot(ob[0] - oa[0], ob[1] - oa[1])
            el_new = math.hypot(nb[0] - na[0], nb[1] - na[1])
            # Edge direction must not flip backward AND curved corners must not pinch to a needle radius!
            if (ob[0] - oa[0]) * (nb[0] - na[0]) + (ob[1] - oa[1]) * (nb[1] - na[1]) <= 1e-9:
                return None
            if el_old > 1e-6 and el_new < 0.45 * el_old:
                return None
            # Collar quad (oa, ob, nb, na) must remain strictly convex CCW
            if (
                _cross2(oa, ob, nb) <= 1e-10
                or _cross2(ob, nb, na) <= 1e-10
                or _cross2(nb, na, oa) <= 1e-10
                or _cross2(na, oa, ob) <= 1e-10
            ):
                return None
        return out

    all_pts: list[tuple[float, float]] = list(pts)
    collar_faces: list[tuple[int, ...]] = []
    cur_ids: list[int] = list(range(n))

    xs_p = [p[0] for p in pts]
    ys_p = [p[1] for p in pts]
    span_x = max(1e-4, max(xs_p) - min(xs_p))
    span_y = max(1e-4, max(ys_p) - min(ys_p))
    span_min = min(span_x, span_y)

    # 1. Self-adapting concentric inward bisector collar(s) (up to 3 rings) with 2:1 curved-arc decimation
    if n >= 6 and span_min >= 0.40:
        for _collar_i in range(3):
            cur_pts = [all_pts[i] for i in cur_ids]
            mc = len(cur_pts)
            elens = [math.hypot(cur_pts[(i + 1) % mc][0] - cur_pts[i][0], cur_pts[(i + 1) % mc][1] - cur_pts[i][1]) for i in range(mc)]
            short_thr = min(0.95, 0.45 * max(elens))
            short_arc_e = [i for i in range(mc) if elens[i] < short_thr]
            if len(short_arc_e) < 3:
                break
            med_short = sorted(elens[i] for i in short_arc_e)[len(short_arc_e) // 2]
            d_base = min(0.50, max(med_short * 1.60, min(0.24, span_min * 0.03)))
            off_pts = None
            for f_try in (1.0, 0.72, 0.50):
                off_pts = _offset_inward_safe(cur_pts, d_base * f_try)
                if off_pts is not None:
                    break
            if off_pts is None:
                break
            keep = [True] * mc
            idx_scan = 0
            while idx_scan < mc - 1:
                nxt_1 = (idx_scan + 1) % mc
                nxt_2 = (idx_scan + 2) % mc
                if (
                    keep[idx_scan]
                    and keep[nxt_2]
                    and elens[idx_scan] < short_thr
                    and elens[nxt_1] < short_thr
                ):
                    p0 = cur_pts[idx_scan]
                    p1 = cur_pts[nxt_1]
                    p2 = cur_pts[nxt_2]
                    v1x, v1y = p0[0] - p1[0], p0[1] - p1[1]
                    v2x, v2y = p2[0] - p1[0], p2[1] - p1[1]
                    l12 = math.hypot(v1x, v1y) * math.hypot(v2x, v2y)
                    if l12 > 1e-12 and (v1x * v2x + v1y * v2y) / l12 < -0.60:
                        keep[nxt_1] = False
                        idx_scan += 2
                        continue
                idx_scan += 1
            if sum(1 for k in keep if k) < 4:
                keep = [True] * mc
            # Validate decimated inner polygon stays strictly CCW & non-degenerate before committing
            kept_pos = [k for k in range(mc) if keep[k]]
            dec_pts = [off_pts[k] for k in kept_pos]
            if _signed_area_2d(dec_pts) <= 0.10 * max(_signed_area_2d(cur_pts), 1e-8):
                break
            nxt_map: dict[int, int] = {}
            nxt_ids: list[int] = []
            for k_pos in kept_pos:
                ni = len(all_pts)
                all_pts.append(off_pts[k_pos])
                nxt_map[k_pos] = ni
                nxt_ids.append(ni)
            nk = len(kept_pos)
            for j in range(nk):
                ka = kept_pos[j]
                kb = kept_pos[(j + 1) % nk]
                span = (kb - ka) % mc
                ia_out, ib_out = cur_ids[ka], cur_ids[kb]
                ia_in, ib_in = nxt_map[ka], nxt_map[kb]
                if span == 1:
                    collar_faces.append((ia_out, ib_out, ib_in, ia_in))
                elif span == 2:
                    im_out = cur_ids[(ka + 1) % mc]
                    collar_faces.append((ia_out, im_out, ia_in))
                    collar_faces.append((im_out, ib_out, ib_in, ia_in))
                else:
                    for s_k in range(span):
                        u = cur_ids[(ka + s_k) % mc]
                        v = cur_ids[(ka + s_k + 1) % mc]
                        collar_faces.append((u, v, ib_in if s_k == span - 1 else ia_in))
                    collar_faces.append((ia_in, cur_ids[(ka + span - 1) % mc], ib_in))
            cur_ids = nxt_ids

    # 2. Strict vertex-preserving ear-clipping on `cur_ids` (unlike `tessellate_polygon`, NEVER drops
    #    collinear boundary vertices along pre-balanced straight edges -> ZERO T-junction boundary gaps!)
    m_in = len(cur_ids)
    in_pts = [all_pts[i] for i in cur_ids]
    in_boundary: set[tuple[int, int]] = {
        (min(cur_ids[i], cur_ids[(i + 1) % m_in]), max(cur_ids[i], cur_ids[(i + 1) % m_in]))
        for i in range(m_in)
    }
    in_fixed_limit = len(all_pts)
    tris: list[tuple[int, int, int]] = []
    rem_ids = list(cur_ids)
    ear_guard = len(rem_ids) * len(rem_ids) * 2 + 16
    while len(rem_ids) > 3 and ear_guard > 0:
        ear_guard -= 1
        mr = len(rem_ids)
        best_k = -1
        best_ang = -1.0
        for k_e in range(mr):
            ia = rem_ids[(k_e - 1) % mr]
            ib = rem_ids[k_e]
            ic = rem_ids[(k_e + 1) % mr]
            pa, pb, pc = all_pts[ia], all_pts[ib], all_pts[ic]
            if _cross2(pa, pb, pc) <= 1e-10:
                continue
            blocked = False
            for j_e in range(mr):
                ij = rem_ids[j_e]
                if ij == ia or ij == ib or ij == ic:
                    continue
                pj = all_pts[ij]
                if (
                    _cross2(pa, pb, pj) >= -1e-10
                    and _cross2(pb, pc, pj) >= -1e-10
                    and _cross2(pc, pa, pj) >= -1e-10
                ):
                    blocked = True
                    break
            if blocked:
                continue
            ang_e, _ = _tri_quality(pa, pb, pc)
            if ang_e > best_ang:
                best_ang = ang_e
                best_k = k_e
        if best_k < 0:
            break
        mr = len(rem_ids)
        tris.append((rem_ids[(best_k - 1) % mr], rem_ids[best_k], rem_ids[(best_k + 1) % mr]))
        rem_ids.pop(best_k)
    if len(rem_ids) == 3 and _cross2(all_pts[rem_ids[0]], all_pts[rem_ids[1]], all_pts[rem_ids[2]]) > 1e-10:
        tris.append((rem_ids[0], rem_ids[1], rem_ids[2]))
    if not tris:
        return all_pts, collar_faces

    def _build_edge_adj() -> dict[tuple[int, int], list[int]]:
        adj: dict[tuple[int, int], list[int]] = {}
        for ti, (a, b, c) in enumerate(tris):
            for u, v in ((a, b), (b, c), (c, a)):
                ek = (u, v) if u < v else (v, u)
                adj.setdefault(ek, []).append(ti)
        return adj

    def _delaunay_flips(max_passes: int = 12) -> None:
        for _ in range(max_passes):
            adj = _build_edge_adj()
            flipped_any = False
            touched: set[int] = set()
            for ek, owners in adj.items():
                if ek in in_boundary or len(owners) != 2:
                    continue
                t0_i, t1_i = owners[0], owners[1]
                if t0_i in touched or t1_i in touched:
                    continue
                t0, t1 = tris[t0_i], tris[t1_i]
                u, v = ek
                if (t0[0] == u and t0[1] == v) or (t0[1] == u and t0[2] == v) or (t0[2] == u and t0[0] == v):
                    a, b = u, v
                else:
                    a, b = v, u
                c = next((x for x in t0 if x != a and x != b), -1)
                d = next((x for x in t1 if x != a and x != b), -1)
                if c < 0 or d < 0 or c == d:
                    continue
                pa, pb, pc, pd = all_pts[a], all_pts[b], all_pts[c], all_pts[d]
                if (
                    _cross2(pa, pd, pb) <= 1e-10
                    or _cross2(pd, pb, pc) <= 1e-10
                    or _cross2(pb, pc, pa) <= 1e-10
                    or _cross2(pc, pa, pd) <= 1e-10
                ):
                    continue
                old_q = min(_tri_quality(pa, pb, pc)[0], _tri_quality(pb, pa, pd)[0])
                new_q = min(_tri_quality(pa, pd, pc)[0], _tri_quality(pd, pb, pc)[0])
                if new_q > old_q + 0.35:
                    tris[t0_i] = (a, d, c)
                    tris[t1_i] = (d, b, c)
                    touched.add(t0_i)
                    touched.add(t1_i)
                    flipped_any = True
            if not flipped_any:
                break

    def _insert_interior_pt(px: float, py: float) -> bool:
        for ti, (a, b, c) in enumerate(tris):
            pa, pb, pc = all_pts[a], all_pts[b], all_pts[c]
            c0 = _cross2(pa, pb, (px, py))
            c1 = _cross2(pb, pc, (px, py))
            c2 = _cross2(pc, pa, (px, py))
            if c0 > 1e-9 and c1 > 1e-9 and c2 > 1e-9:
                if min(c0, c1, c2) < 1e-5 * max(abs(_cross2(pa, pb, pc)), 1e-9):
                    return False
                ni = len(all_pts)
                all_pts.append((px, py))
                tris[ti] = (a, b, ni)
                tris.append((b, c, ni))
                tris.append((c, a, ni))
                return True
        return False

    def _smooth_interior(iters: int = 4) -> None:
        if len(all_pts) <= in_fixed_limit:
            return
        for _ in range(iters):
            nbrs: dict[int, set[int]] = {i: set() for i in range(in_fixed_limit, len(all_pts))}
            vtris: dict[int, list[int]] = {i: [] for i in range(in_fixed_limit, len(all_pts))}
            for ti, (a, b, c) in enumerate(tris):
                for vv in (a, b, c):
                    if vv >= in_fixed_limit:
                        vtris[vv].append(ti)
                        nbrs[vv].update(x for x in (a, b, c) if x != vv)
            for vi in range(in_fixed_limit, len(all_pts)):
                ns = nbrs[vi]
                if not ns or not vtris[vi]:
                    continue
                old_p = all_pts[vi]
                ax = sum(all_pts[k][0] for k in ns) / len(ns)
                ay = sum(all_pts[k][1] for k in ns) / len(ns)
                old_min = min(
                    _tri_quality(all_pts[tris[ti][0]], all_pts[tris[ti][1]], all_pts[tris[ti][2]])[0]
                    for ti in vtris[vi]
                )
                cand = (0.50 * old_p[0] + 0.50 * ax, 0.50 * old_p[1] + 0.50 * ay)
                all_pts[vi] = cand
                ok = True
                new_min = 180.0
                for ti in vtris[vi]:
                    a, b, c = tris[ti]
                    if _cross2(all_pts[a], all_pts[b], all_pts[c]) <= 1e-10:
                        ok = False
                        break
                    q0, _ = _tri_quality(all_pts[a], all_pts[b], all_pts[c])
                    if q0 < new_min:
                        new_min = q0
                if not ok or new_min < old_min - 0.05:
                    all_pts[vi] = old_p

    _delaunay_flips(max_passes=12)

    # Regular interior grid points strictly clear of `cur_ids` ring (zero boundary-sliver crowding!)
    ixs = [p[0] for p in in_pts]
    iys = [p[1] for p in in_pts]
    ix0, ix1 = min(ixs), max(ixs)
    iy0, iy1 = min(iys), max(iys)
    isx = max(1e-4, ix1 - ix0)
    isy = max(1e-4, iy1 - iy0)
    in_area = max(1e-6, abs(_signed_area_2d(in_pts)))
    h_in = max(0.08 * math.sqrt(in_area), min(min(isx, isy) / 3.2, math.sqrt(in_area) / 3.5))
    min_clr_in = 0.52 * h_in
    if m_in >= 5 and min(isx, isy) > 2.2 * min_clr_in:
        nx_g = max(2, min(8, int(round(isx / h_in))))
        ny_g = max(2, min(8, int(round(isy / h_in))))
        added_g: list[tuple[float, float]] = []
        for ix in range(1, nx_g):
            gx = ix0 + isx * (ix / nx_g)
            for iy in range(1, ny_g):
                gy = iy0 + isy * (iy / ny_g)
                if _dist_to_ring(gx, gy, in_pts) >= min_clr_in and all(
                    math.hypot(gx - ox, gy - oy) >= 0.60 * h_in for ox, oy in added_g
                ):
                    if _insert_interior_pt(gx, gy):
                        added_g.append((gx, gy))
        if added_g:
            _delaunay_flips(max_passes=14)
            _smooth_interior(iters=5)
            _delaunay_flips(max_passes=12)

    # Guarded single-pass interior sliver cleanup (ONLY splits long non-boundary interior edges >= 0.35*h_in -> 0 spirals!)
    for _ in range(4):
        worst_ti = -1
        worst_a = 16.5
        for ti, (a, b, c) in enumerate(tris):
            ang_t, _ = _tri_quality(all_pts[a], all_pts[b], all_pts[c])
            if ang_t < worst_a:
                worst_a = ang_t
                worst_ti = ti
        if worst_ti < 0:
            break
        adj_s = _build_edge_adj()
        a, b, c = tris[worst_ti]
        cand_e: list[tuple[float, tuple[int, int]]] = []
        for u, v in ((a, b), (b, c), (c, a)):
            ek = (u, v) if u < v else (v, u)
            if ek not in in_boundary and len(adj_s.get(ek, ())) == 2:
                el = math.hypot(all_pts[v][0] - all_pts[u][0], all_pts[v][1] - all_pts[u][1])
                if el >= 0.35 * h_in:
                    cand_e.append((el, ek))
        if not cand_e:
            break
        cand_e.sort(reverse=True)
        best_ek = cand_e[0][1]
        t0_i, t1_i = adj_s[best_ek]
        t0, t1 = tris[t0_i], tris[t1_i]
        u, v = best_ek
        ea, eb = (u, v) if ((t0[0] == u and t0[1] == v) or (t0[1] == u and t0[2] == v) or (t0[2] == u and t0[0] == v)) else (v, u)
        ec = next((x for x in t0 if x != ea and x != eb), -1)
        ed = next((x for x in t1 if x != ea and x != eb), -1)
        if ec < 0 or ed < 0:
            break
        mx = 0.5 * (all_pts[ea][0] + all_pts[eb][0])
        my = 0.5 * (all_pts[ea][1] + all_pts[eb][1])
        ni = len(all_pts)
        all_pts.append((mx, my))
        tris[t0_i] = (ea, ni, ec)
        tris[t1_i] = (ni, eb, ec)
        tris.append((eb, ni, ed))
        tris.append((ni, ea, ed))
        _delaunay_flips(max_passes=10)
        _smooth_interior(iters=3)
        _delaunay_flips(max_passes=8)

    # 3. Greedy convex quad pairing across inner edges (high quad ratio, zero starbursts!)
    adj_final = _build_edge_adj()
    pair_cands: list[tuple[float, int, int, tuple[int, int, int, int]]] = []
    for ek, owners in adj_final.items():
        if ek in in_boundary or len(owners) != 2:
            continue
        t0_i, t1_i = owners[0], owners[1]
        t0, t1 = tris[t0_i], tris[t1_i]
        u, v = ek
        if (t0[0] == u and t0[1] == v) or (t0[1] == u and t0[2] == v) or (t0[2] == u and t0[0] == v):
            a, b = u, v
        else:
            a, b = v, u
        c = next((x for x in t0 if x != a and x != b), -1)
        d = next((x for x in t1 if x != a and x != b), -1)
        if c < 0 or d < 0 or c == d:
            continue
        q = (a, d, b, c)
        qpts = [all_pts[idx] for idx in q]
        ok_q = True
        min_qa = 180.0
        max_qa = 0.0
        q_lens: list[float] = []
        for k in range(4):
            p_prev = qpts[(k - 1) % 4]
            p_cur = qpts[k]
            p_next = qpts[(k + 1) % 4]
            if _cross2(p_prev, p_cur, p_next) <= 1e-10:
                ok_q = False
                break
            v1x, v1y = p_prev[0] - p_cur[0], p_prev[1] - p_cur[1]
            v2x, v2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
            l1 = math.hypot(v1x, v1y)
            l2 = math.hypot(v2x, v2y)
            q_lens.append(l2)
            if l1 < 1e-8 or l2 < 1e-8:
                ok_q = False
                break
            ang = math.degrees(math.acos(max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))))
            if ang < min_qa:
                min_qa = ang
            if ang > max_qa:
                max_qa = ang
        if not ok_q or min_qa < 32.0 or max_qa > 148.0:
            continue
        q_area = 0.5 * (abs(_cross2(qpts[0], qpts[1], qpts[2])) + abs(_cross2(qpts[0], qpts[2], qpts[3])))
        q_max_e = max(q_lens)
        q_asp = (q_max_e * q_max_e) / max(q_area, 1e-12)
        if q_asp > 6.5:
            continue
        pair_cands.append((min_qa, t0_i, t1_i, q))

    pair_cands.sort(key=lambda it: it[0], reverse=True)
    used_tris: set[int] = set()
    out_faces: list[tuple[int, ...]] = list(collar_faces)
    for _score, t0_i, t1_i, q in pair_cands:
        if t0_i in used_tris or t1_i in used_tris:
            continue
        used_tris.add(t0_i)
        used_tris.add(t1_i)
        out_faces.append(q)
    for ti, tri in enumerate(tris):
        if ti not in used_tris:
            out_faces.append(tri)
    return all_pts, out_faces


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
    meta: dict[str, Any] = field(default_factory=dict)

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
        self._cross_walls: list[dict[str, Any]] = []
        self.cross_walls: dict[str, dict[str, Any]] = {}
        self._step_straddle_events: list[dict[str, Any]] = []
        self.last_weld_info: dict[str, Any] | None = None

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
        sub_fps: list[Footprint2D] = []
        if (
            full_closed
            and len(surviving) >= 2
            and surviving[0][0] <= 1e-6
            and surviving[-1][1] >= total_l - 1e-6
        ):
            sa_start, sb_start = surviving[0]
            sa_end, sb_end = surviving[-1]
            fp_end = self.footprint.extract_subpath(sa_end, sb_end)
            fp_start = self.footprint.extract_subpath(sa_start, sb_start)
            comb_pts = list(fp_end.points) + list(fp_start.points[1:])
            sub_fps.append(Footprint2D(comb_pts, closed=False, is_ccw=self.footprint.is_ccw))
            for sa, sb in surviving[1:-1]:
                sub_fps.append(self.footprint.extract_subpath(sa, sb))
        else:
            for sa, sb in surviving:
                sub_fps.append(self.footprint.extract_subpath(sa, sb))

        for sub_fp in sub_fps:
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
        margin: float | None = None,
        casing_overlap: float = 0.024,
        embed_into_casing: float = 0.008,
    ) -> list[bmesh.types.BMVert]:
        """Build a flush-grounded base plinth strictly anchored to `ground_z` (zero floating gap!).

        When `margin is None` (default), computes per-opening casing-tuck cuts:
        `cut_margin = max(0.0, op_casing_overlap - embed_into_casing)` (default `+16 mm`,
        reading `op.meta.get("casing_overlap")` if present, clamping cleanly to `0.0` for
        uncased bay/sectional openings so the plinth never pokes past `[s0, s1]`) so exterior
        plinth runs tuck `8 mm` cleanly behind door casings (`0.0 mm` bare wall sliver!).
        """
        gz = float(self.z_bot if ground_z is None else ground_z)
        h_eff = max(0.05, float(height)) + max(0.0, float(embed_below))
        z_start = gz - max(0.0, float(embed_below))
        proj = max(0.012, float(projection))
        bev = min(max(0.004, float(top_bevel)), h_eff * 0.25, proj * 0.5)
        # Chamfer the hidden inside-wall bottom tail upward at 45 deg so plinth underside NEVER
        # coplanarly z-fights with WallShellBuilder's bottom cap at `z_bot == ground_z` AND the
        # 6-vertex cross-section stays strictly convex with ZERO 3 mm ear-clip end-cap slivers!
        ew = max(0.005, float(embed_wall))
        bot_chamf = min(ew + 0.003, h_eff * 0.25)
        plinth_prof = [
            (-ew, bot_chamf),
            (0.002, 0.0),
            (proj, 0.0),
            (proj, h_eff - bev),
            (proj - bev, h_eff),
            (-ew, h_eff),
        ]
        if margin is not None:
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
                margin=float(margin),
                cap_ends=True,
            )

        z_lo = z_start
        z_hi = z_start + h_eff
        emb_c = max(0.0, float(embed_into_casing))
        def_clap = max(0.0, float(casing_overlap))
        uncased_kinds = {
            "bay", "garage", "garage_door", "sectional", "sectional_door",
            "archway", "portal", "pass_through", "uncased",
        }
        custom_cuts: list[tuple[float, float, float, float]] = []

        def _add_op_cut(item: Any, is_exclusion: bool = False) -> None:
            if item is None:
                return
            if isinstance(item, OpeningRecord):
                if item.z_head < z_lo - 0.002 or item.z_sill > z_hi + 0.002:
                    return
                meta = getattr(item, "meta", None)
                if isinstance(meta, dict) and "casing_overlap" in meta:
                    op_clap = max(0.0, float(meta["casing_overlap"]))
                elif str(item.kind).strip().lower() in uncased_kinds:
                    op_clap = 0.0
                else:
                    op_clap = def_clap
                cut_m = max(0.0, op_clap - emb_c)
                custom_cuts.append((float(item.s0) - cut_m, float(item.s1) + cut_m, z_lo, z_hi))
            elif isinstance(item, dict):
                iz0 = float(item.get("z0", item.get("z_sill", -1e9)))
                iz1 = float(item.get("z1", item.get("z_head", 1e9)))
                if iz1 < z_lo - 0.002 or iz0 > z_hi + 0.002:
                    return
                if "s0" in item and "s1" in item:
                    wid = item.get("wall_id")
                    if wid is not None and wid != "perimeter":
                        gs0, gs1 = self._resolve_s_interval(wid, float(item["s0"]), float(item["s1"]))
                    else:
                        gs0, gs1 = float(item["s0"]), float(item["s1"])
                    if "casing_overlap" in item:
                        cut_m = max(0.0, float(item["casing_overlap"]) - emb_c)
                    elif is_exclusion or str(item.get("kind", "")).strip().lower() in ({"wall_vent", "exclusion"} | uncased_kinds):
                        cut_m = 0.0
                    else:
                        cut_m = max(0.0, def_clap - emb_c)
                    custom_cuts.append((gs0 - cut_m, gs1 + cut_m, z_lo, z_hi))
            elif isinstance(item, (tuple, list)) and len(item) >= 4:
                sa, sb, iz0, iz1 = float(item[0]), float(item[1]), float(item[2]), float(item[3])
                if iz1 >= z_lo - 0.002 and iz0 <= z_hi + 0.002:
                    cut_m = 0.0 if is_exclusion else max(0.0, def_clap - emb_c)
                    custom_cuts.append((min(sa, sb) - cut_m, max(sa, sb) + cut_m, z_lo, z_hi))

        for op in self._openings:
            _add_op_cut(op["record"], is_exclusion=False)
        for ex in self._exclusions:
            _add_op_cut(ex, is_exclusion=True)
        for op in (openings or ()):
            _add_op_cut(op, is_exclusion=False)
        for ex in (exclusion_zones or ()):
            _add_op_cut(ex, is_exclusion=True)

        return self.add_horizontal_trim(
            bm,
            plinth_prof,
            z_base=z_start,
            s0=s0,
            s1=s1,
            wall_id=wall_id,
            openings=None,
            exclusion_zones=custom_cuts,
            mat_idx=mat_idx,
            margin=0.0,
            cap_ends=True,
            respect_builder_openings=False,
            respect_builder_exclusions=False,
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

        # 4. Compute minimal structural Z-ticks per vertical perimeter line `j` so openings on one wall
        #    NEVER shoot phantom 10 cm needle slices across unrelated flat walls (ZERO T-junctions, ZERO
        #    elongated bands, ZERO redundant loops — strictly shared vertices along every vertical line!).
        line_z_idxs: list[list[int]] = []
        for j_line in range(n_s_verts):
            j_prev = (j_line - 1) % n_cols if fp.closed else (j_line - 1)
            j_next = j_line if j_line < n_cols else -1
            req_k: set[int] = {0}
            for jc in (j_prev, j_next):
                if jc < 0 or jc >= n_cols:
                    continue
                for k in range(n_rows):
                    cur_s = solid[jc][k]
                    prev_s = solid[jc][k - 1] if k > 0 else False
                    next_s = solid[jc][k + 1] if k + 1 < n_rows else False
                    if cur_s != prev_s:
                        req_k.add(k)
                    if cur_s != next_s:
                        req_k.add(k + 1)
            line_z_idxs.append(sorted(req_k))

        # Precompute horizontal plan turn angle at every perimeter line `j_line` so we distinguish
        # smooth multi-chord curved arcs (`turn < 20 deg`, short chords `< 0.78 m`) from standalone
        # architectural 30..60 deg chamfer walls (`20 < turn < 62 deg` at both ends, `w_in >= 0.78 m`).
        line_turn_deg: list[float] = [0.0] * n_s_verts
        for j_line in range(n_s_verts):
            if not fp.closed and (j_line == 0 or j_line == n_s_verts - 1):
                continue
            j_p = (j_line - 1) % n_cols
            j_n = j_line % n_cols
            v_p = out_xy[j_line] - out_xy[j_p]
            v_n = out_xy[(j_n + 1) % n_cols if fp.closed else (j_n + 1)] - out_xy[j_line]
            if v_p.length > 1e-6 and v_n.length > 1e-6:
                d_tn = max(-1.0, min(1.0, float(v_p.normalized().dot(v_n.normalized()))))
                line_turn_deg[j_line] = math.degrees(math.acos(d_tn))

        # Identify standalone unopened architectural chamfer columns (`w_in >= 0.78 m` with 20..62 deg
        # turns at BOTH ends, e.g. a 45-deg building corner chamfer) so Z-tick propagation never chops
        # their vertical corner edges into stacked 45-deg facets (which look like an 8-gon cylinder).
        chamfer_lines: set[int] = set()
        for j in range(n_cols):
            jn = (j + 1) % n_cols if fp.closed else (j + 1)
            w_in_c = float((in_xy[jn] - in_xy[j]).length)
            is_full_c = all(solid[j][k] for k in range(n_rows) if z_breaks[k + 1] <= col_z_top[j] + 1e-5)
            if (
                is_full_c
                and w_in_c >= 0.78
                and (20.0 < line_turn_deg[j] < 62.0)
                and (20.0 < line_turn_deg[jn] < 62.0)
            ):
                chamfer_lines.add(j)
                chamfer_lines.add(jn)

        # Propagate Z-ticks across narrow/medium full piers (`w_in < 1.85 m`, excluding standalone
        # 30..60 deg architectural corner chamfer lines) AND narrow curved/stepped spandrel/header
        # columns (`w_in < 0.78 m`) so parapet steps never shoot `5 deg` needle diagonals down arc chords!
        for _prop_pass in range(6):
            changed_prop = False
            for j in range(n_cols):
                jn = (j + 1) % n_cols if fp.closed else (j + 1)
                w_in = float((in_xy[jn] - in_xy[j]).length)
                is_full_pier = all(solid[j][k] for k in range(n_rows) if z_breaks[k + 1] <= col_z_top[j] + 1e-5)
                if is_full_pier and w_in < 1.85 and not (j in chamfer_lines and jn in chamfer_lines):
                    spans_prop = [(0, max((k + 1 for k in range(n_rows) if solid[j][k]), default=0))]
                elif w_in < 0.78:
                    spans_prop = []
                    kc_p = 0
                    while kc_p < n_rows:
                        if not solid[j][kc_p]:
                            kc_p += 1
                            continue
                        ks_p = kc_p
                        while kc_p < n_rows and solid[j][kc_p]:
                            kc_p += 1
                        spans_prop.append((ks_p, kc_p))
                else:
                    continue
                for ks_p, ke_p in spans_prop:
                    z_lo_p = z_breaks[ks_p]
                    z_hi_p = z_breaks[ke_p]
                    orig_l = list(line_z_idxs[j])
                    orig_r = list(line_z_idxs[jn])
                    if j not in chamfer_lines:
                        for k in orig_r:
                            zk = z_breaks[k]
                            if (z_lo_p + 0.20) <= zk <= (z_hi_p - 0.20) and all(
                                abs(zk - z_breaks[kl]) >= 0.35 for kl in line_z_idxs[j]
                            ):
                                line_z_idxs[j].append(k)
                                changed_prop = True
                    if jn not in chamfer_lines:
                        for k in orig_l:
                            zk = z_breaks[k]
                            if (z_lo_p + 0.20) <= zk <= (z_hi_p - 0.20) and all(
                                abs(zk - z_breaks[kr]) >= 0.35 for kr in line_z_idxs[jn]
                            ):
                                line_z_idxs[jn].append(k)
                                changed_prop = True
                    line_z_idxs[j] = sorted(set(line_z_idxs[j]))
                    line_z_idxs[jn] = sorted(set(line_z_idxs[jn]))
            if not changed_prop:
                break

        # Detect raised floor-sill small bottom steps (`0.005 < dz0 <= 0.22 m` and `dz0 < 0.16 * w_col`)
        # bordering an opening jamb on full-height piers, and pre-plan exact shared-vertex L-ring
        # geometric corner expansions along the bottom cap edge & opening jamb reveal (`0` slivers, `0` T-junctions!).
        col_bot_lring: dict[int, dict[str, Any]] = {}
        jamb_extra_zs: dict[tuple[int, int, int], list[float]] = {}  # (j_line, k_lo, k_hi) -> sorted extra z
        for j in range(n_cols):
            jn = (j + 1) % n_cols if fp.closed else (j + 1)
            j_prev = (j - 1) % n_cols if fp.closed else (j - 1)
            j_next = (j + 1) % n_cols if fp.closed else (j + 1)
            # Only full bottom-anchored solid spans (`k_start == 0` reaching `col_z_top[j]`)
            if not all(solid[j][k] for k in range(n_rows) if z_breaks[k + 1] <= col_z_top[j] + 1e-5):
                continue
            k_top_j = max((k + 1 for k in range(n_rows) if solid[j][k]), default=0)
            if k_top_j <= 0:
                continue
            w_out_c = float((out_xy[jn] - out_xy[j]).length)
            w_in_c = float((in_xy[jn] - in_xy[j]).length)
            w_min_c = min(w_out_c, w_in_c)
            if w_min_c < 0.45:
                continue
            ks_l_c = [k for k in line_z_idxs[j] if 0 <= k <= k_top_j]
            ks_r_c = [k for k in line_z_idxs[jn] if 0 <= k <= k_top_j]
            if not ks_l_c or ks_l_c[0] != 0:
                ks_l_c = [0] + ks_l_c
            if ks_l_c[-1] != k_top_j:
                ks_l_c.append(k_top_j)
            if not ks_r_c or ks_r_c[0] != 0:
                ks_r_c = [0] + ks_r_c
            if ks_r_c[-1] != k_top_j:
                ks_r_c.append(k_top_j)

            dz_l = (z_breaks[ks_l_c[1]] - z_breaks[0]) if len(ks_l_c) >= 3 else 1e9
            dz_r = (z_breaks[ks_r_c[1]] - z_breaks[0]) if len(ks_r_c) >= 3 else 1e9
            l_open = (fp.closed or j > 0) and (len(ks_l_c) >= 3) and (not solid[j_prev][ks_l_c[1]])
            r_open = (fp.closed or j < n_cols - 1) and (len(ks_r_c) >= 3) and (not solid[j_next][ks_r_c[1]])
            l_small = l_open and (0.005 < dz_l <= 0.22) and (dz_l < 0.16 * w_min_c) and (ks_l_c[1] not in ks_r_c)
            r_small = r_open and (0.005 < dz_r <= 0.22) and (dz_r < 0.16 * w_min_c) and (ks_r_c[1] not in ks_l_c)
            if l_small == r_small:
                continue  # handle single-side small step cleanly (or symmetric both-side handled via propagation)
            from_left = l_small
            j_jamb = j if from_left else jn
            ks_step = ks_l_c if from_left else ks_r_c
            dz0 = dz_l if from_left else dz_r
            k_sill = ks_step[1]
            k_major = ks_step[2]
            z_bot_0 = z_breaks[0]
            z_maj = z_breaks[k_major]
            h_maj = z_maj - z_bot_0
            ks_opp_c = ks_r_c if from_left else ks_l_c
            opp_mid_c = [k for k in ks_opp_c if 0 < k < k_major]
            is_tall_narrow = (w_min_c < 1.40) and (h_maj > 1.8 * w_min_c)
            r_lim = min((0.30 if is_tall_narrow else 0.46) * w_min_c, 0.44 * h_maj)
            r_vals: list[float] = []
            r_cur = dz0 * 2.4
            while r_cur < r_lim and len(r_vals) < 4:
                r_vals.append(r_cur)
                r_cur *= 2.6
            if r_vals and r_lim > r_vals[-1] * 1.40 and len(r_vals) < 5:
                r_vals.append(r_lim)
            elif not r_vals and r_lim > dz0 * 1.4:
                r_vals.append(min((0.29 if is_tall_narrow else 0.42) * w_min_c, 0.42 * h_maj))
            if r_vals:
                z_extras = [z_bot_0 + rv for rv in r_vals]
                # On tall narrow piers (`w < 1.40m, h > 1.8*w`), keep `r_vals` strictly geometric (`<= 0.30*w_min_c`),
                # stretch only the outermost ring's `z_extra` within safe `<= 2.2*dr` slope, and register one shared
                # upper jamb reveal tick (`z_hi_jamb = 0.61 * h_maj`) so the upper closure forms 3 pure convex quads
                # + 1 balanced triangle (`>= 16.0 deg`, `0` starbursts, `0` bottom-cap slivers!).
                z_hi_jamb = None
                if is_tall_narrow and (z_maj - z_extras[-1]) > 1.6 * w_min_c:
                    dr_last = (r_vals[-1] - r_vals[-2]) if len(r_vals) >= 2 else r_vals[-1]
                    z_prev_r = z_extras[-2] if len(z_extras) >= 2 else z_bot_0
                    z_stretch = min(z_bot_0 + 0.25 * h_maj, z_prev_r + 2.2 * dr_last)
                    if z_stretch > z_extras[-1] + 0.04:
                        z_extras[-1] = z_stretch
                    if k_major in ks_opp_c and not opp_mid_c:
                        zh_cand = z_bot_0 + 0.61 * h_maj
                        if zh_cand > z_extras[-1] + 0.25 and zh_cand < z_maj - 0.25:
                            z_hi_jamb = zh_cand
                col_bot_lring[j] = {
                    "from_left": from_left,
                    "r_vals": r_vals,
                    "u_fracs": [rv / max(w_out_c, 1e-5) for rv in r_vals],
                    "z_extras": z_extras,
                    "z_hi_jamb": z_hi_jamb,
                    "k_sill": k_sill,
                    "k_major": k_major,
                    "k_top": k_top_j,
                }
                jk = (j_jamb, k_sill, k_major)
                extra_jamb_list = list(z_extras) + ([z_hi_jamb] if z_hi_jamb is not None else [])
                jamb_extra_zs[jk] = sorted(set(jamb_extra_zs.get(jk, []) + extra_jamb_list))

        v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}
        jamb_v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}
        bot_v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

        def _get_v(side: int, j_idx: int, k_idx: int) -> bmesh.types.BMVert:
            jj = (j_idx % n_cols) if fp.closed else j_idx
            key = (side, jj, k_idx)
            v = v_cache.get(key)
            if v is None:
                xy = out_xy[jj] if side == 0 else in_xy[jj]
                v = bm.verts.new((xy.x, xy.y, z_breaks[k_idx]))
                v_cache[key] = v
            return v

        def _get_jamb_extra_v(side: int, j_idx: int, z_val: float) -> bmesh.types.BMVert:
            jj = (j_idx % n_cols) if fp.closed else j_idx
            key = (side, jj, int(round(z_val * 100000.0)))
            v = jamb_v_cache.get(key)
            if v is None:
                xy = out_xy[jj] if side == 0 else in_xy[jj]
                v = bm.verts.new((xy.x, xy.y, float(z_val)))
                jamb_v_cache[key] = v
            return v

        def _get_bot_extra_v(side: int, j_col: int, step_idx: int, u_frac: float) -> bmesh.types.BMVert:
            key = (side, j_col, step_idx)
            v = bot_v_cache.get(key)
            if v is None:
                jn_c = (j_col + 1) % n_cols if fp.closed else (j_col + 1)
                p_l = out_xy[j_col] if side == 0 else in_xy[j_col]
                p_r = out_xy[jn_c] if side == 0 else in_xy[jn_c]
                px = p_l.x * (1.0 - u_frac) + p_r.x * u_frac
                py = p_l.y * (1.0 - u_frac) + p_r.y * u_frac
                v = bm.verts.new((px, py, z_breaks[0]))
                bot_v_cache[key] = v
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

        def _add_planar_span(
            side: int,
            j_left: int,
            j_right: int,
            k_bot: int,
            k_top: int,
            mat_idx: int,
            reverse_side: bool,
        ) -> None:
            jl = (j_left % n_cols) if fp.closed else j_left
            jr = (j_right % n_cols) if fp.closed else j_right
            ks_l = [k for k in line_z_idxs[jl] if k_bot <= k <= k_top]
            ks_r = [k for k in line_z_idxs[jr] if k_bot <= k <= k_top]
            if not ks_l or ks_l[0] != k_bot:
                ks_l = [k_bot] + ks_l
            if ks_l[-1] != k_top:
                ks_l.append(k_top)
            if not ks_r or ks_r[0] != k_bot:
                ks_r = [k_bot] + ks_r
            if ks_r[-1] != k_top:
                ks_r.append(k_top)

            if len(ks_l) == 2 and len(ks_r) == 2:
                v_bl = _get_v(side, jl, k_bot)
                v_br = _get_v(side, jr, k_bot)
                v_tr = _get_v(side, jr, k_top)
                v_tl = _get_v(side, jl, k_top)
                quad = (v_br, v_bl, v_tl, v_tr) if reverse_side else (v_bl, v_br, v_tr, v_tl)
                _add_quad(quad, mat_idx)
                return

            # Balanced local density-transition planar meshing:
            # Whenever one vertical edge has >= 2 more Z-ticks than the opposite edge (e.g. a window/vent
            # opening next to a full-height pier), collapse interior tick pairs via 1 interior 2->1 apex
            # vertex (max valence <= 5, min angle >= 22 deg, max aspect <= 6x — ZERO radial starbursts or 3-deg slivers!)
            nl, nr = len(ks_l), len(ks_r)
            col_w = max(
                float((out_xy[jr] - out_xy[jl]).length if side == 0 else (in_xy[jr] - in_xy[jl]).length),
                1e-4,
            )
            xy_l = out_xy[jl] if side == 0 else in_xy[jl]
            xy_r = out_xy[jr] if side == 0 else in_xy[jr]

            def _emit_poly(vs_ord: tuple[bmesh.types.BMVert, ...]) -> None:
                # Guard: if a sloped quad has an acute corner (< 23 deg), split cleanly along its
                # shorter/better diagonal into 2 flat transition tris (`min_angle >= 15 deg`)!
                if len(vs_ord) == 4:
                    cos_v = [v.co for v in vs_ord]
                    min_qa = 180.0
                    for ic in range(4):
                        da = cos_v[(ic - 1) % 4] - cos_v[ic]
                        db = cos_v[(ic + 1) % 4] - cos_v[ic]
                        la, lb = da.length, db.length
                        if la > 1e-7 and lb > 1e-7:
                            ang_c = math.degrees(math.acos(max(-1.0, min(1.0, float(da.dot(db)) / (la * lb)))))
                            if ang_c < min_qa:
                                min_qa = ang_c
                    if min_qa < 23.0:
                        d02 = (cos_v[0] - cos_v[2]).length
                        d13 = (cos_v[1] - cos_v[3]).length
                        if d02 <= d13:
                            _emit_poly((vs_ord[0], vs_ord[1], vs_ord[2]))
                            _emit_poly((vs_ord[0], vs_ord[2], vs_ord[3]))
                        else:
                            _emit_poly((vs_ord[0], vs_ord[1], vs_ord[3]))
                            _emit_poly((vs_ord[1], vs_ord[2], vs_ord[3]))
                        return
                vs_w = tuple(reversed(vs_ord)) if reverse_side else vs_ord
                if flip_wind:
                    vs_w = tuple(reversed(vs_w))
                try:
                    nf = bm.faces.new(vs_w)
                    nf.material_index = mat_idx
                    created_faces.append(nf)
                except ValueError:
                    pass

            # Build mutable chains of (BMVert, u_frac, z_val) on left (u=0) and right (u=1)
            chain_l: list[tuple[bmesh.types.BMVert, float, float]] = [
                (_get_v(side, jl, k), 0.0, z_breaks[k]) for k in ks_l
            ]
            chain_r: list[tuple[bmesh.types.BMVert, float, float]] = [
                (_get_v(side, jr, k), 1.0, z_breaks[k]) for k in ks_r
            ]

            def _make_mid_v(u_f: float, z_v: float) -> bmesh.types.BMVert:
                px = xy_l.x * (1.0 - u_f) + xy_r.x * u_f
                py = xy_l.y * (1.0 - u_f) + xy_r.y * u_f
                return bm.verts.new((px, py, z_v))

            # Fast-path: geometric L-ring corner expansion for raised floor-sill small steps on wide piers!
            lring = col_bot_lring.get(jl) if (k_bot == 0 and k_top == col_bot_lring.get(jl, {}).get("k_top")) else None
            if lring is not None:
                from_left = bool(lring["from_left"])
                r_vals_lr = lring["r_vals"]
                u_fracs_lr = lring["u_fracs"]
                z_extras_lr = lring["z_extras"]
                k_sill_lr = int(lring["k_sill"])
                k_maj_lr = int(lring["k_major"])
                j_jamb_lr = jl if from_left else jr
                v_corner0 = _get_v(side, j_jamb_lr, 0)
                v_sill0 = _get_v(side, j_jamb_lr, k_sill_lr)
                lr_rings: list[tuple[bmesh.types.BMVert, bmesh.types.BMVert, bmesh.types.BMVert]] = []
                for idx_r, (uf_raw, ze_val) in enumerate(zip(u_fracs_lr, z_extras_lr)):
                    uf_eff = uf_raw if from_left else (1.0 - uf_raw)
                    vb_r = _get_bot_extra_v(side, jl, idx_r, uf_eff)
                    vd_r = _make_mid_v(uf_eff, ze_val)
                    vl_r = _get_jamb_extra_v(side, j_jamb_lr, ze_val)
                    lr_rings.append((vb_r, vd_r, vl_r))
                vb0, vd0, vl0 = lr_rings[0]
                if from_left:
                    _emit_poly((v_corner0, vb0, vd0, v_sill0))
                    _emit_poly((v_sill0, vd0, vl0))
                else:
                    _emit_poly((vb0, v_corner0, v_sill0, vd0))
                    _emit_poly((vd0, v_sill0, vl0))
                prev_lr = lr_rings[0]
                for cur_lr in lr_rings[1:]:
                    if from_left:
                        _emit_poly((prev_lr[0], cur_lr[0], cur_lr[1], prev_lr[1]))
                        _emit_poly((prev_lr[1], cur_lr[1], cur_lr[2], prev_lr[2]))
                    else:
                        _emit_poly((cur_lr[0], prev_lr[0], prev_lr[1], cur_lr[1]))
                        _emit_poly((cur_lr[1], prev_lr[1], prev_lr[2], cur_lr[2]))
                    prev_lr = cur_lr
                vb_last, vd_last, vl_last = lr_rings[-1]
                uf_last = u_fracs_lr[-1] if from_left else (1.0 - u_fracs_lr[-1])
                z_maj_v = z_breaks[k_maj_lr]
                v_maj_j = _get_v(side, j_jamb_lr, k_maj_lr)
                v_top_j = _get_v(side, j_jamb_lr, k_top)
                j_opp = jr if from_left else jl
                ks_opp = ks_r if from_left else ks_l
                ks_jamb_hi = [k for k in (ks_l if from_left else ks_r) if k >= k_maj_lr]
                if not ks_jamb_hi or ks_jamb_hi[0] != k_maj_lr:
                    ks_jamb_hi = [k_maj_lr] + ks_jamb_hi
                if ks_jamb_hi[-1] != k_top:
                    ks_jamb_hi.append(k_top)
                v_bot_opp = _get_v(side, j_opp, 0)
                v_top_opp = _get_v(side, j_opp, k_top)
                opp_mid_ticks = [k for k in ks_opp if 0 < k < k_maj_lr]
                if k_maj_lr in ks_opp:
                    # Opposite edge already has `k_major` -> bridge cleanly; on tall narrow piers add 1 balanced
                    # mid-height junction vertex so the upper corner NEVER pinches below 15 deg!
                    v_maj_opp = _get_v(side, j_opp, k_maj_lr)
                    if not opp_mid_ticks:
                        z_hi_lr = lring.get("z_hi_jamb")
                        if z_hi_lr is not None:
                            z_m_n = 0.48 * z_maj_v
                            u_m_n = 0.44 if from_left else 0.56
                            v_mn = _make_mid_v(u_m_n, z_m_n)
                            vl_hi = _get_jamb_extra_v(side, j_jamb_lr, float(z_hi_lr))
                            if from_left:
                                _emit_poly((vb_last, v_bot_opp, v_mn, vd_last))
                                _emit_poly((vl_last, vd_last, v_mn, vl_hi))
                                _emit_poly((vl_hi, v_mn, v_maj_opp, v_maj_j))
                                _emit_poly((v_bot_opp, v_maj_opp, v_mn))
                            else:
                                _emit_poly((v_bot_opp, vb_last, vd_last, v_mn))
                                _emit_poly((v_mn, vd_last, vl_last, vl_hi))
                                _emit_poly((v_mn, vl_hi, v_maj_j, v_maj_opp))
                                _emit_poly((v_bot_opp, v_mn, v_maj_opp))
                        elif from_left:
                            _emit_poly((vb_last, v_bot_opp, v_maj_opp, vd_last))
                            _emit_poly((vl_last, vd_last, v_maj_opp, v_maj_j))
                        else:
                            _emit_poly((v_bot_opp, vb_last, vd_last, v_maj_opp))
                            _emit_poly((v_maj_opp, vd_last, vl_last, v_maj_j))
                    else:
                        opp_lo_k = [0] + opp_mid_ticks + [k_maj_lr]
                        if from_left:
                            _emit_poly((vb_last, v_bot_opp, vd_last))
                            for ii_o in range(len(opp_lo_k) - 1):
                                _emit_poly((_get_v(side, j_opp, opp_lo_k[ii_o]), _get_v(side, j_opp, opp_lo_k[ii_o + 1]), vd_last))
                            _emit_poly((vl_last, vd_last, v_maj_opp, v_maj_j))
                        else:
                            _emit_poly((v_bot_opp, vb_last, vd_last))
                            for ii_o in range(len(opp_lo_k) - 1):
                                _emit_poly((_get_v(side, j_opp, opp_lo_k[ii_o]), vd_last, _get_v(side, j_opp, opp_lo_k[ii_o + 1])))
                            _emit_poly((v_maj_opp, vd_last, vl_last, v_maj_j))
                    # Remaining upper region `[k_maj_lr .. k_top]` passes to normal balanced chain pairing!
                    chain_l = [(_get_v(side, jl, k), 0.0, z_breaks[k]) for k in ks_l if k >= k_maj_lr]
                    chain_r = [(_get_v(side, jr, k), 1.0, z_breaks[k]) for k in ks_r if k >= k_maj_lr]
                elif len(ks_opp) == 2 and len(ks_jamb_hi) == 2:
                    # Wide pier with clean opposite edge `(0, k_top)` -> 1 balanced interior junction `v_mid`!
                    u_m = (min(0.62, max(uf_last + 0.35 * (1.0 - uf_last), 0.48))) if from_left else (
                        max(0.38, min(uf_last - 0.35 * uf_last, 0.52))
                    )
                    v_mid_lr = _make_mid_v(u_m, z_maj_v)
                    if from_left:
                        _emit_poly((vb_last, v_bot_opp, v_mid_lr, vd_last))
                        _emit_poly((vl_last, vd_last, v_mid_lr, v_maj_j))
                        _emit_poly((v_bot_opp, v_top_opp, v_mid_lr))
                        _emit_poly((v_maj_j, v_mid_lr, v_top_opp, v_top_j))
                    else:
                        _emit_poly((v_bot_opp, vb_last, vd_last, v_mid_lr))
                        _emit_poly((v_mid_lr, vd_last, vl_last, v_maj_j))
                        _emit_poly((v_bot_opp, v_mid_lr, v_top_opp))
                        _emit_poly((v_top_opp, v_mid_lr, v_maj_j, v_top_j))
                    return
                else:
                    # General opposite multi-tick edge where `k_opp_m` is strictly above `z_maj_v`:
                    # place `v_mid_lr` so `(vb_last, v_bot_opp, v_mid_lr, vd_last)` stays a pure convex quad
                    # (`min_angle >= 23 deg`) -> drops corner `v_bot_opp` valence below starburst threshold!
                    k_opp_m = next((k for k in ks_opp if z_breaks[k] > z_maj_v + 1e-4), ks_opp[-1])
                    v_opp_m = _get_v(side, j_opp, k_opp_m)
                    u_m = (min(0.62, max(uf_last + 0.40 * (1.0 - uf_last), 0.58))) if from_left else (
                        max(0.38, min(uf_last - 0.40 * uf_last, 0.42))
                    )
                    z_mid_drop = max(z_extras_lr[-1] + 0.30, min(z_maj_v - 0.45, 0.66 * z_maj_v))
                    if z_mid_drop >= z_maj_v - 0.15:
                        z_mid_drop = 0.5 * (z_extras_lr[-1] + z_maj_v)
                    v_mid_lr = _make_mid_v(u_m, z_mid_drop)
                    opp_lo = [k for k in ks_opp if k <= k_opp_m]
                    if from_left:
                        _emit_poly((vb_last, v_bot_opp, v_mid_lr, vd_last))
                        _emit_poly((vl_last, vd_last, v_mid_lr, v_maj_j))
                        for ii_o in range(len(opp_lo) - 1):
                            _emit_poly((_get_v(side, j_opp, opp_lo[ii_o]), _get_v(side, j_opp, opp_lo[ii_o + 1]), v_mid_lr))
                        _emit_poly((v_maj_j, v_mid_lr, v_opp_m))
                        chain_l = [(_get_v(side, jl, k), 0.0, z_breaks[k]) for k in ks_l if k >= k_maj_lr]
                        chain_r = [(_get_v(side, jr, k), 1.0, z_breaks[k]) for k in ks_r if k >= k_opp_m]
                    else:
                        _emit_poly((v_bot_opp, vb_last, vd_last, v_mid_lr))
                        _emit_poly((v_mid_lr, vd_last, vl_last, v_maj_j))
                        for ii_o in range(len(opp_lo) - 1):
                            _emit_poly((_get_v(side, j_opp, opp_lo[ii_o]), v_mid_lr, _get_v(side, j_opp, opp_lo[ii_o + 1])))
                        _emit_poly((v_opp_m, v_mid_lr, v_maj_j))
                        chain_r = [(_get_v(side, jr, k), 1.0, z_breaks[k]) for k in ks_r if k >= k_maj_lr]
                        chain_l = [(_get_v(side, jl, k), 0.0, z_breaks[k]) for k in ks_l if k >= k_opp_m]

            # Reduce excess interior ticks via local 2->1 transition vertices until |len_l - len_r| <= 1
            while len(chain_l) >= len(chain_r) + 2:
                # Pick interior pair (idx, idx+1) with smallest vertical gap to cap with 1 balanced triangle
                best_i = min(range(1, len(chain_l) - 2), key=lambda i: chain_l[i + 1][2] - chain_l[i][2])
                va, ua, za = chain_l[best_i]
                vb, ub, zb = chain_l[best_i + 1]
                z_mid = 0.5 * (za + zb)
                u_step = min(0.42, max(0.18, 0.55 * (zb - za) / col_w))
                u_new = min(0.55, max(ua, ub) + u_step)
                vm = _make_mid_v(u_new, z_mid)
                _emit_poly((va, vm, vb))
                # Replace (va, vb) in chain_l? No, keep va & vb? Connect prev->va->vm and vm->vb->next cleanly
                # by inserting vm and closing the two flanking quads if adjacent to endpoints, or advancing chain:
                if best_i == 1 and len(chain_l) == 4 and len(chain_r) == 2:
                    v_bl, _, _ = chain_l[0]
                    v_tl, _, _ = chain_l[3]
                    v_br, _, _ = chain_r[0]
                    v_tr, _, _ = chain_r[1]
                    _emit_poly((v_bl, v_br, vm, va))
                    _emit_poly((vb, vm, v_tr, v_tl))
                    _emit_poly((v_br, v_tr, vm))
                    chain_l = []
                    chain_r = []
                    break
                # General fallback: emit quad-cap using next vertex on opposite side via clean midpoint
                v_prev = chain_l[best_i - 1][0]
                v_next = chain_l[best_i + 2][0]
                _emit_poly((v_prev, vm, va))
                _emit_poly((vb, vm, v_next))
                chain_l = chain_l[:best_i] + [(vm, u_new, z_mid)] + chain_l[best_i + 2:]

            while len(chain_r) >= len(chain_l) + 2:
                best_i = min(range(1, len(chain_r) - 2), key=lambda i: chain_r[i + 1][2] - chain_r[i][2])
                va, ua, za = chain_r[best_i]
                vb, ub, zb = chain_r[best_i + 1]
                z_mid = 0.5 * (za + zb)
                u_step = min(0.42, max(0.18, 0.55 * (zb - za) / col_w))
                u_new = max(0.45, min(ua, ub) - u_step)
                vm = _make_mid_v(u_new, z_mid)
                _emit_poly((va, vb, vm))
                if best_i == 1 and len(chain_r) == 4 and len(chain_l) == 2:
                    v_bl, _, _ = chain_l[0]
                    v_tl, _, _ = chain_l[1]
                    v_br, _, _ = chain_r[0]
                    v_tr, _, _ = chain_r[3]
                    _emit_poly((v_bl, v_br, va, vm))
                    _emit_poly((vm, vb, v_tr, v_tl))
                    _emit_poly((v_bl, vm, v_tl))
                    chain_l = []
                    chain_r = []
                    break
                v_prev = chain_r[best_i - 1][0]
                v_next = chain_r[best_i + 2][0]
                _emit_poly((v_prev, va, vm))
                _emit_poly((vm, vb, v_next))
                chain_r = chain_r[:best_i] + [(vm, u_new, z_mid)] + chain_r[best_i + 2:]

            if not chain_l or not chain_r:
                return

            # Now |len(chain_l) - len(chain_r)| <= 1 -> pair cleanly with at most 1 single wide transition tri!
            il, ir = 0, 0
            nl_c, nr_c = len(chain_l), len(chain_r)
            while il < nl_c - 1 or ir < nr_c - 1:
                vl0, _, zl0 = chain_l[il]
                vr0, _, zr0 = chain_r[ir]
                rem_l = (nl_c - 1) - il
                rem_r = (nr_c - 1) - ir
                if rem_l > 0 and rem_r > 0:
                    if rem_l == rem_r:
                        _emit_poly((vl0, vr0, chain_r[ir + 1][0], chain_l[il + 1][0]))
                        il += 1
                        ir += 1
                    elif rem_l > rem_r:
                        # Advance left by 1 tri at whichever step minimizes height mismatch
                        if chain_l[il + 1][2] <= chain_r[ir + 1][2] or rem_r == 0:
                            _emit_poly((vl0, vr0, chain_l[il + 1][0]))
                            il += 1
                        else:
                            _emit_poly((vl0, vr0, chain_r[ir + 1][0], chain_l[il + 1][0]))
                            il += 1
                            ir += 1
                    else:
                        if chain_r[ir + 1][2] <= chain_l[il + 1][2] or rem_l == 0:
                            _emit_poly((vl0, vr0, chain_r[ir + 1][0]))
                            ir += 1
                        else:
                            _emit_poly((vl0, vr0, chain_r[ir + 1][0], chain_l[il + 1][0]))
                            il += 1
                            ir += 1
                elif rem_l > 0:
                    _emit_poly((vl0, vr0, chain_l[il + 1][0]))
                    il += 1
                else:
                    _emit_poly((vl0, vr0, chain_r[ir + 1][0]))
                    ir += 1

        for j in range(n_cols):
            jn = (j + 1) % n_cols if fp.closed else (j + 1)
            j_prev = (j - 1) % n_cols if fp.closed else (j - 1)
            j_next = (j + 1) % n_cols if fp.closed else (j + 1)

            # Group contiguous solid vertical spans [k_start .. k_end) in column `j`
            k_cur = 0
            while k_cur < n_rows:
                if not solid[j][k_cur]:
                    k_cur += 1
                    continue
                k_start = k_cur
                while k_cur < n_rows and solid[j][k_cur]:
                    k_cur += 1
                k_end = k_cur  # solid covers z_breaks[k_start .. k_end]

                # 1. Outer & Inner vertical wall spans (clean minimal Z-ticks!)
                _add_planar_span(0, j, jn, k_start, k_end, self.mat_ext, reverse_side=False)
                _add_planar_span(1, j, jn, k_start, k_end, self.mat_int, reverse_side=True)

                # 2. Bottom cap or opening header reveal (sharing any L-ring bottom stepping verts -> 0 T-junctions!)
                mat_b = self.mat_bot if k_start == 0 else self.mat_reveal
                lr_bot = col_bot_lring.get(j) if (k_start == 0 and k_end == col_bot_lring.get(j, {}).get("k_top")) else None
                if lr_bot is not None:
                    fl_b = bool(lr_bot["from_left"])
                    ufs_b = lr_bot["u_fracs"]
                    seq_out = [_get_v(0, j, 0)]
                    seq_in = [_get_v(1, j, 0)]
                    pairs_b = (
                        [(idx_r, uf) for idx_r, uf in enumerate(ufs_b)]
                        if fl_b
                        else [(idx_r, 1.0 - uf) for idx_r, uf in reversed(list(enumerate(ufs_b)))]
                    )
                    for idx_r, uf_e in pairs_b:
                        seq_out.append(_get_bot_extra_v(0, j, idx_r, uf_e))
                        seq_in.append(_get_bot_extra_v(1, j, idx_r, uf_e))
                    seq_out.append(_get_v(0, jn, 0))
                    seq_in.append(_get_v(1, jn, 0))
                    for bi_s in range(len(seq_out) - 1):
                        _add_quad((seq_in[bi_s], seq_in[bi_s + 1], seq_out[bi_s + 1], seq_out[bi_s]), mat_b)
                else:
                    _add_quad(
                        (_get_v(1, j, k_start), _get_v(1, jn, k_start), _get_v(0, jn, k_start), _get_v(0, j, k_start)),
                        mat_b,
                    )

                # 3. Top cap or opening sill reveal
                is_parapet_top = (k_end == n_rows) or (z_breaks[k_end] >= col_z_top[j] - 1e-5)
                mat_t = self.mat_top if is_parapet_top else self.mat_reveal
                _add_quad(
                    (_get_v(0, j, k_end), _get_v(0, jn, k_end), _get_v(1, jn, k_end), _get_v(1, j, k_end)),
                    mat_t,
                )

                # 4. Left jamb / parapet step-riser / open start end-cap (strictly follows line_z_idxs[j] + L-ring Zs!)
                ks_left_span = [k for k in line_z_idxs[j] if k_start <= k <= k_end]
                for idx_kl in range(len(ks_left_span) - 1):
                    ka, kb = ks_left_span[idx_kl], ks_left_span[idx_kl + 1]
                    has_left = (fp.closed or j > 0) and all(solid[j_prev][kk] for kk in range(ka, kb))
                    if not has_left:
                        is_riser = (fp.closed or j > 0) and (z_breaks[ka] >= col_z_top[j_prev] - 1e-5)
                        mat_l = self.mat_ext if (is_riser or (not fp.closed and j == 0)) else self.mat_reveal
                        ex_zs_l = jamb_extra_zs.get((j, ka, kb))
                        if ex_zs_l:
                            v_in_seq = [_get_v(1, j, ka)] + [_get_jamb_extra_v(1, j, zv) for zv in ex_zs_l] + [_get_v(1, j, kb)]
                            v_out_seq = [_get_v(0, j, ka)] + [_get_jamb_extra_v(0, j, zv) for zv in ex_zs_l] + [_get_v(0, j, kb)]
                            for qi_l in range(len(v_in_seq) - 1):
                                _add_quad((v_in_seq[qi_l], v_out_seq[qi_l], v_out_seq[qi_l + 1], v_in_seq[qi_l + 1]), mat_l)
                        else:
                            _add_quad(
                                (_get_v(1, j, ka), _get_v(0, j, ka), _get_v(0, j, kb), _get_v(1, j, kb)),
                                mat_l,
                            )

                # 5. Right jamb / parapet step-riser / open end end-cap (strictly follows line_z_idxs[jn] + L-ring Zs!)
                jn_key = (jn % n_cols) if fp.closed else jn
                ks_right_span = [k for k in line_z_idxs[jn_key] if k_start <= k <= k_end]
                for idx_kr in range(len(ks_right_span) - 1):
                    ka, kb = ks_right_span[idx_kr], ks_right_span[idx_kr + 1]
                    has_right = (fp.closed or j < n_cols - 1) and all(solid[j_next][kk] for kk in range(ka, kb))
                    if not has_right:
                        is_riser = (fp.closed or j < n_cols - 1) and (z_breaks[ka] >= col_z_top[j_next] - 1e-5)
                        mat_r = self.mat_ext if (is_riser or (not fp.closed and j == n_cols - 1)) else self.mat_reveal
                        ex_zs_r = jamb_extra_zs.get((jn_key, ka, kb))
                        if ex_zs_r:
                            v_out_seq = [_get_v(0, jn, ka)] + [_get_jamb_extra_v(0, jn, zv) for zv in ex_zs_r] + [_get_v(0, jn, kb)]
                            v_in_seq = [_get_v(1, jn, ka)] + [_get_jamb_extra_v(1, jn, zv) for zv in ex_zs_r] + [_get_v(1, jn, kb)]
                            for qi_r in range(len(v_in_seq) - 1):
                                _add_quad((v_out_seq[qi_r], v_in_seq[qi_r], v_in_seq[qi_r + 1], v_out_seq[qi_r + 1]), mat_r)
                        else:
                            _add_quad(
                                (_get_v(0, jn, ka), _get_v(1, jn, ka), _get_v(1, jn, kb), _get_v(0, jn, kb)),
                                mat_r,
                            )

        created_faces = [f for f in created_faces if f.is_valid]
        if quadflow._island_signed_volume(bm.verts, created_faces) < -1e-11:
            bmesh.ops.reverse_faces(bm, faces=created_faces)
        for f in created_faces:
            f.normal_update()
        quadflow.subdivide_elongated_coplanar_quads(bm, max_quad_aspect=8.0, uv_name="UVMap")
        quadflow._apply_uv_rect_to_faces(bm, list(bm.faces), "UVMap")
        return list(bm.verts)

    # ------------------------------------------------------------------
    # Cross-Walls, Bulkheads, Interior Wainscot/Baseboard & Welded Build
    # ------------------------------------------------------------------

    @staticmethod
    def _ray_hit_footprint_2d(origin: Vector, direction: Vector, fp: Footprint2D) -> float | None:
        """Return smallest positive ray distance `t` from `origin` along unit 2D `direction` hitting `fp`."""
        n = len(fp.points)
        edge_count = n if fp.closed else (n - 1)
        dx, dy = float(direction.x), float(direction.y)
        ox, oy = float(origin.x), float(origin.y)
        best_t: float | None = None
        for i in range(edge_count):
            ax, ay = fp.points[i]
            bx, by = fp.points[(i + 1) % n]
            ex, ey = bx - ax, by - ay
            denom = dx * ey - dy * ex
            if abs(denom) < 1e-10:
                continue
            rx, ry = ax - ox, ay - oy
            t = (rx * ey - ry * ex) / denom
            u = (rx * dy - ry * dx) / denom
            if t > 1e-5 and -1e-5 <= u <= 1.0 + 1e-5:
                if best_t is None or t < best_t:
                    best_t = t
        return best_t

    def add_cross_wall(
        self,
        p0: Sequence[float],
        p1: Sequence[float],
        wall_t: float | None = None,
        z_bot: float | None = None,
        z_top: float | None = None,
        *,
        wall_id: str | None = None,
        openings: Sequence[dict[str, Any]] | None = None,
        align_to_parapet_step: bool = True,
        seat_into_perimeter: bool = True,
        mat_ext: int | None = None,
        mat_int: int | None = None,
        mat_top: int | None = None,
        mat_bot: int | None = None,
        mat_reveal: int | None = None,
    ) -> dict[str, Any]:
        """Register a watertight interior partition or roof bulkhead cross-wall segment.

        - Automatically detects and corrects roof bulkheads that straddle across a stepped
          parapet transition by `> 12 mm` (`wall_step_straddle` guard, `align_to_parapet_step=True`),
          aligning the bulkhead's low-side outer face flush with the parapet step plane so L/T
          stepped parapet junctions NEVER leave protruding corner notches!
        - Optional `openings` dicts (`{s0, s1, z0, z1, kind, name}`) carve true full-depth cutouts
          and return genuine `OpeningRecord`s registered on `self.openings` for `add_window_assembly`
          and `doors.build_hinged_door_assembly`.
        - Physically welded into the perimeter wall shell when building via `build_welded` / `build_object`.
        """
        v0 = Vector((float(p0[0]), float(p0[1])))
        v1 = Vector((float(p1[0]), float(p1[1])))
        seg_v = v1 - v0
        seg_len = seg_v.length
        if seg_len < 1e-3:
            raise ValueError(f"Cross-wall {wall_id!r} endpoints are coincident.")
        d_wall = seg_v / seg_len
        n_wall = Vector((d_wall.y, -d_wall.x))  # matches _edge_outward_normal_2d(v0, v1, ccw=True)

        wt_c = max(0.04, float(self.wall_t if wall_t is None else wall_t))
        zb_c = float(self.z_bot if z_bot is None else z_bot)
        if z_top is None:
            zt_c = self._z_top_at(0.0)
        else:
            zt_c = float(z_top)
        if zt_c <= zb_c + 1e-4:
            raise ValueError(f"Cross-wall {wall_id!r} height must be positive ({zb_c}..{zt_c}).")

        wid = str(wall_id) if wall_id else f"cross_wall_{len(self._cross_walls) + 1:02d}"

        # 1. Stepped Parapet Bulkhead Straddling Guard (`wall_step_straddle`)
        straddle_info: dict[str, Any] | None = None
        steps = self.get_parapet_steps()
        if steps:
            for st in steps:
                z_low = float(st["z_low"])
                z_high = float(st["z_high"])
                if zt_c <= z_low + 0.05:
                    continue
                t_into_high = (st["tangent"] * float(st["high_dir"])).normalized()
                if abs(t_into_high.dot(n_wall)) < 0.90:
                    continue
                p_step = 0.5 * (st["p_out"] + st["p_in"])
                # Verify step lies near an endpoint (or span) of this cross-wall along d_wall
                proj_s = (p_step - v0).dot(d_wall)
                if proj_s < -self.wall_t * 2.8 or proj_s > seg_len + self.wall_t * 2.8:
                    continue
                signed_center = (v0 - p_step).dot(t_into_high)
                low_face_off = signed_center - 0.5 * wt_c
                high_face_off = signed_center + 0.5 * wt_c
                if low_face_off < -0.012 and high_face_off > 0.012:
                    straddle_m = abs(low_face_off)
                    straddle_info = {
                        "code": "wall_step_straddle",
                        "wall_id": wid,
                        "step_s": float(st["s"]),
                        "z_low": z_low,
                        "z_high": z_high,
                        "straddle_m": round(straddle_m, 5),
                        "aligned": bool(align_to_parapet_step),
                    }
                    self._step_straddle_events.append(straddle_info)
                    if align_to_parapet_step:
                        shift = t_into_high * (-low_face_off)
                        v0 = v0 + shift
                        v1 = v1 + shift
                    break

        # 2. Clean Endpoint Seating Into Perimeter Wall (for robust MANIFOLD boolean welding, 0 exterior poke-through)
        if seat_into_perimeter and self.footprint.closed:
            mid_v = 0.5 * (v0 + v1)
            half_l = 0.5 * (v1 - v0).length
            embed_target = min(0.5 * self.wall_t, 0.08)
            ext_guard = max(0.035, self.wall_t * 0.15)
            # Endpoint v0 (along -d_wall from mid_v)
            t_in0 = self._ray_hit_footprint_2d(mid_v, -d_wall, self.inner_footprint)
            t_out0 = self._ray_hit_footprint_2d(mid_v, -d_wall, self.footprint)
            if t_in0 is not None and t_out0 is not None and t_out0 > t_in0 + 0.01:
                if (t_in0 - 0.08) <= half_l <= (t_out0 + 0.08):
                    t_seat0 = min(t_in0 + embed_target, t_out0 - ext_guard)
                    if t_seat0 > 0.05:
                        v0 = mid_v - d_wall * t_seat0
            # Endpoint v1 (along +d_wall from mid_v)
            t_in1 = self._ray_hit_footprint_2d(mid_v, d_wall, self.inner_footprint)
            t_out1 = self._ray_hit_footprint_2d(mid_v, d_wall, self.footprint)
            if t_in1 is not None and t_out1 is not None and t_out1 > t_in1 + 0.01:
                if (t_in1 - 0.08) <= half_l <= (t_out1 + 0.08):
                    t_seat1 = min(t_in1 + embed_target, t_out1 - ext_guard)
                    if t_seat1 > 0.05:
                        v1 = mid_v + d_wall * t_seat1

        # 3. Construct internal open WallShellBuilder centered strictly on [v0, v1]
        p0_ext = v0 + n_wall * (0.5 * wt_c)
        p1_ext = v1 + n_wall * (0.5 * wt_c)
        fp_cw = Footprint2D([(p0_ext.x, p0_ext.y), (p1_ext.x, p1_ext.y)], closed=False, is_ccw=True)
        cw_builder = WallShellBuilder(
            fp_cw,
            wall_t=wt_c,
            z_bot=zb_c,
            z_top=zt_c,
            mat_ext=self.mat_ext if mat_ext is None else int(mat_ext),
            mat_int=self.mat_int if mat_int is None else int(mat_int),
            mat_reveal=self.mat_reveal if mat_reveal is None else int(mat_reveal),
            mat_top=self.mat_top if mat_top is None else int(mat_top),
            mat_bot=self.mat_bot if mat_bot is None else int(mat_bot),
        )

        # Shift any opening local s coordinates if v0 was extended inward during perimeter seating
        s_shift = (Vector((float(p0[0]), float(p0[1]))) - v0).dot(d_wall)
        cw_openings: dict[str, OpeningRecord] = {}
        for idx_o, od in enumerate(openings or ()):
            os0 = float(od.get("s0", od.get("u0", 0.0))) + s_shift
            os1 = float(od.get("s1", od.get("u1", 0.0))) + s_shift
            oz0 = float(od.get("z0", od.get("z_sill", zb_c)))
            oz1 = float(od.get("z1", od.get("z_head", zt_c)))
            okind = str(od.get("kind", "window"))
            oname = str(od.get("name", f"{wid}_{okind}_{idx_o + 1:02d}"))
            rec = cw_builder.add_opening(0, os0, os1, oz0, oz1, kind=okind, name=oname)
            rec.wall_id = wid
            cw_openings[oname] = rec
            self.openings[oname] = rec

        cw_rec = {
            "wall_id": wid,
            "p0": v0,
            "p1": v1,
            "wall_t": wt_c,
            "z_bot": zb_c,
            "z_top": zt_c,
            "normal": n_wall,
            "direction": d_wall,
            "builder": cw_builder,
            "openings": cw_openings,
            "step_straddle": straddle_info,
        }
        self._cross_walls.append(cw_rec)
        self.cross_walls[wid] = cw_rec
        return cw_rec

    def _extract_interior_subpath(self, sa: float, sb: float) -> Footprint2D:
        """Extract an open subpath along `self.inner_footprint` matching perimeter S interval `[sa, sb]`."""
        fp = self.footprint
        fp_in = self.inner_footprint
        total_l = fp.total_length
        sa_c = max(0.0, min(total_l, float(sa)))
        sb_c = max(0.0, min(total_l, float(sb)))
        if sb_c - sa_c < 1e-5:
            raise ValueError(f"Interior subpath interval [{sa_c}, {sb_c}] is empty.")
        _, pi_start, _, _ = self._sample_pair_at_s(sa_c)
        _, pi_end, _, _ = self._sample_pair_at_s(sb_c)
        pts: list[tuple[float, float]] = [(pi_start.x, pi_start.y)]
        n = len(fp.points)
        edge_count = n if fp.closed else (n - 1)
        for i in range(1, edge_count):
            si = fp.s_coords[i]
            if sa_c + 1e-5 < si < sb_c - 1e-5:
                pts.append(fp_in.points[i % n])
        pts.append((pi_end.x, pi_end.y))
        return Footprint2D(pts, closed=False, is_ccw=fp.is_ccw)

    def _collect_interior_cladding_cuts(
        self,
        z_lo: float,
        z_hi: float,
        *,
        casing_overlap: float = 0.024,
        embed_into_casing: float = 0.008,
        cut_margin: float | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[tuple[float, float]]:
        """Compute opening/exclusion S cuts that tuck interior cladding INSIDE door/window casings (0 mm sliver gap!)."""
        if cut_margin is not None:
            cm = float(cut_margin)
            pad = max(0.002, abs(cm)) if cm < 0.0 else max(0.0, cm)
        else:
            pad = max(0.002, float(casing_overlap) - max(0.0, float(embed_into_casing)))
        return self._collect_trim_cuts(
            z_lo,
            z_hi,
            openings=openings,
            exclusion_zones=exclusion_zones,
            margin=pad,
            respect_builder_openings=respect_builder_openings,
            respect_builder_exclusions=respect_builder_exclusions,
        )

    def _sweep_interior_profile(
        self,
        bm: bmesh.types.BMesh,
        profile_in_2d: Sequence[tuple[float, float]],
        z_base: float,
        *,
        wall_id: str | int | None = None,
        s0: float | None = None,
        s1: float | None = None,
        casing_overlap: float = 0.024,
        embed_into_casing: float = 0.008,
        cut_margin: float | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        mat_idx: int = 0,
        side: str = "in",
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[bmesh.types.BMVert]:
        """Sweep an interior cladding profile `[(d_into_room, dz), ...]` along perimeter or cross-wall faces."""
        if wall_id is not None and str(wall_id) in self.cross_walls:
            cw_b: WallShellBuilder = self.cross_walls[str(wall_id)]["builder"]
            verts: list[bmesh.types.BMVert] = []
            side_low = str(side).strip().lower()
            if side_low in ("in", "neg", "both"):
                verts.extend(
                    cw_b._sweep_interior_profile(
                        bm,
                        profile_in_2d,
                        z_base,
                        wall_id=0,
                        s0=s0,
                        s1=s1,
                        casing_overlap=casing_overlap,
                        embed_into_casing=embed_into_casing,
                        cut_margin=cut_margin,
                        openings=openings,
                        exclusion_zones=exclusion_zones,
                        mat_idx=mat_idx,
                        side="in",
                        respect_builder_openings=respect_builder_openings,
                        respect_builder_exclusions=respect_builder_exclusions,
                    )
                )
            if side_low in ("out", "pos", "both"):
                # On the +normal (outer) face of a cross-wall, positive d_out projects into that room
                prof_out = [(float(d_in), float(dz)) for d_in, dz in profile_in_2d]
                verts.extend(
                    cw_b.add_horizontal_trim(
                        bm,
                        prof_out,
                        z_base,
                        wall_id=0,
                        s0=s0,
                        s1=s1,
                        openings=openings,
                        exclusion_zones=exclusion_zones,
                        mat_idx=mat_idx,
                        margin=(
                            max(0.002, abs(float(cut_margin)))
                            if (cut_margin is not None and float(cut_margin) < 0.0)
                            else (
                                float(cut_margin)
                                if cut_margin is not None
                                else max(0.002, float(casing_overlap) - max(0.0, float(embed_into_casing)))
                            )
                        ),
                        cap_ends=True,
                        respect_builder_openings=respect_builder_openings,
                        respect_builder_exclusions=respect_builder_exclusions,
                    )
                )
            return verts

        prof_in = [(float(p[0]), float(p[1])) for p in profile_in_2d]
        if len(prof_in) < 2:
            return []
        # Convert `d_into_room` (>0 into room, <0 embedded into wall) -> `d_out` for inner_footprint
        # (where +d_out points into masonry wall and -d_out projects into room!)
        prof_sweep = [(-d_room, dz) for d_room, dz in reversed(prof_in)]
        z_lo = float(z_base) + min(p[1] for p in prof_in)
        z_hi = float(z_base) + max(p[1] for p in prof_in)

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

        cuts = self._collect_interior_cladding_cuts(
            z_lo,
            z_hi,
            casing_overlap=casing_overlap,
            embed_into_casing=embed_into_casing,
            cut_margin=cut_margin,
            openings=openings,
            exclusion_zones=exclusion_zones,
            respect_builder_openings=respect_builder_openings,
            respect_builder_exclusions=respect_builder_exclusions,
        )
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
                self.inner_footprint,
                prof_sweep,
                closed_path=True,
                closed_profile=True,
                up_lock="+Z",
                mat_idx=mat_idx,
                cap_ends=False,
                z_base=z_base,
            )

        surviving = _subtract_intervals([(span_s0, span_s1)], norm_cuts, min_len=0.02)
        verts_out: list[bmesh.types.BMVert] = []
        ext_start_corner = (wall_id is not None and wall_id != "perimeter" and s0 is None and self.footprint.closed)
        ext_end_corner = (wall_id is not None and wall_id != "perimeter" and s1 is None and self.footprint.closed)
        sub_in_list: list[Footprint2D] = []
        if (
            full_closed
            and len(surviving) >= 2
            and surviving[0][0] <= 1e-6
            and surviving[-1][1] >= total_l - 1e-6
        ):
            sa_start, sb_start = surviving[0]
            sa_end, sb_end = surviving[-1]
            try:
                in_end = self._extract_interior_subpath(sa_end, sb_end)
                in_start = self._extract_interior_subpath(sa_start, sb_start)
                comb_pts = list(in_end.points) + list(in_start.points[1:])
                sub_in_list.append(Footprint2D(comb_pts, closed=False, is_ccw=self.footprint.is_ccw))
            except ValueError:
                pass
            for sa, sb in surviving[1:-1]:
                try:
                    sub_in_list.append(self._extract_interior_subpath(sa, sb))
                except ValueError:
                    continue
        else:
            for sa, sb in surviving:
                try:
                    sub_in = self._extract_interior_subpath(sa, sb)
                except ValueError:
                    continue
                ext_a = 0.010 if (ext_start_corner and abs(sa - span_s0) < 1e-4) else 0.0
                ext_b = 0.010 if (ext_end_corner and abs(sb - span_s1) < 1e-4) else 0.0
                if ext_a > 0.0 or ext_b > 0.0:
                    sub_in = _extend_open_fp_2d(sub_in, ext_a, ext_b)
                sub_in_list.append(sub_in)

        for sub_in in sub_in_list:
            verts_out.extend(
                sweep_profile_along_path(
                    bm,
                    sub_in,
                    prof_sweep,
                    closed_path=False,
                    closed_profile=True,
                    up_lock="+Z",
                    mat_idx=mat_idx,
                    cap_ends=True,
                    z_base=z_base,
                )
            )
        return verts_out

    def add_interior_wainscot(
        self,
        bm: bmesh.types.BMesh,
        z_bot: float,
        z_top: float,
        *,
        wall_id: str | int | None = None,
        s0: float | None = None,
        s1: float | None = None,
        thickness: float = 0.012,
        cap_height: float = 0.055,
        cap_thickness: float = 0.016,
        cap_bevel: float = 0.004,
        embed_wall: float = 0.014,
        casing_overlap: float = 0.024,
        embed_into_casing: float = 0.008,
        cut_margin: float | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        mat_panel: int = 0,
        mat_cap: int | None = None,
        baseboard_height: float = 0.0,
        baseboard_thickness: float = 0.015,
        mat_baseboard: int | None = None,
        side: str = "in",
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[bmesh.types.BMVert]:
        """Sweep interior wainscot panels (+ optional accent cap rail & baseboard) along interior wall spans.

        Automatically subtracts overlapping doors & windows using `pad = casing_overlap - embed_into_casing`
        (default `24 mm - 8 mm = 16 mm`) so wainscot, cap rail, and baseboard ALWAYS tuck cleanly `8 mm`
        inside the interior door/window casing flange — guaranteeing `0.0 mm` bare wall sliver gaps!
        """
        zb = float(z_bot)
        zt = float(z_top)
        if zt <= zb + 0.04:
            return []
        th = max(0.005, float(thickness))
        ew = max(0.002, float(embed_wall))
        ch = max(0.0, min(float(cap_height), (zt - zb) * 0.4))
        panel_top = zt - ch if ch > 1e-4 else zt

        verts: list[bmesh.types.BMVert] = []
        # 1. Main wainscot panel (sits cleanly above baseboard if present, embedded `ew >= 14 mm` into wall -> 0 B2B!)
        ew = max(0.014, float(embed_wall))
        panel_bot = (zb + float(baseboard_height) - 0.006) if baseboard_height > 1e-4 else zb
        panel_prof = [
            (-ew, 0.0),
            (th, 0.0),
            (th, panel_top - panel_bot),
            (-ew, panel_top - panel_bot),
        ]
        verts.extend(
            self._sweep_interior_profile(
                bm,
                panel_prof,
                z_base=panel_bot,
                wall_id=wall_id,
                s0=s0,
                s1=s1,
                casing_overlap=casing_overlap,
                embed_into_casing=embed_into_casing,
                cut_margin=cut_margin,
                openings=openings,
                exclusion_zones=exclusion_zones,
                mat_idx=int(mat_panel),
                side=side,
                respect_builder_openings=respect_builder_openings,
                respect_builder_exclusions=respect_builder_exclusions,
            )
        )

        # 2. Optional top accent cap rail (stepped back-face & 6 mm Z-lap over panel, 3 mm deeper casing tuck -> 0 ZF!)
        trim_tuck = min(float(casing_overlap) - 0.004, float(embed_into_casing) + 0.003)
        trim_cm = (float(cut_margin) - 0.003) if (cut_margin is not None and float(cut_margin) > 0.005) else cut_margin
        if ch > 1e-4:
            cth = max(th + 0.004, float(cap_thickness))
            cbev = min(max(0.0, float(cap_bevel)), ch * 0.35, cth * 0.35)
            ew_cap = max(0.004, ew - 0.003)
            cap_prof = [
                (-ew_cap, -0.006),
                (cth, -0.006),
                (cth, ch - cbev),
                (cth - cbev, ch),
                (-ew_cap, ch),
            ]
            verts.extend(
                self._sweep_interior_profile(
                    bm,
                    cap_prof,
                    z_base=panel_top,
                    wall_id=wall_id,
                    s0=s0,
                    s1=s1,
                    casing_overlap=casing_overlap,
                    embed_into_casing=trim_tuck,
                    cut_margin=trim_cm,
                    openings=openings,
                    exclusion_zones=exclusion_zones,
                    mat_idx=int(mat_panel if mat_cap is None else mat_cap),
                    side=side,
                    respect_builder_openings=respect_builder_openings,
                    respect_builder_exclusions=respect_builder_exclusions,
                )
            )

        # 3. Optional integrated baseboard along bottom edge (stepped back-face & casing tuck -> 0 ZF!)
        if baseboard_height > 1e-4:
            verts.extend(
                self.add_interior_baseboard(
                    bm,
                    zb,
                    height=float(baseboard_height),
                    wall_id=wall_id,
                    s0=s0,
                    s1=s1,
                    thickness=max(th + 0.004, float(baseboard_thickness)),
                    embed_wall=max(0.004, ew - 0.003),
                    casing_overlap=casing_overlap,
                    embed_into_casing=trim_tuck,
                    cut_margin=trim_cm,
                    openings=openings,
                    exclusion_zones=exclusion_zones,
                    mat_idx=int(mat_panel if mat_baseboard is None else mat_baseboard),
                    side=side,
                    respect_builder_openings=respect_builder_openings,
                    respect_builder_exclusions=respect_builder_exclusions,
                )
            )
        return verts

    def add_interior_baseboard(
        self,
        bm: bmesh.types.BMesh,
        z_bot: float,
        height: float = 0.11,
        *,
        wall_id: str | int | None = None,
        s0: float | None = None,
        s1: float | None = None,
        thickness: float = 0.014,
        top_bevel: float = 0.004,
        embed_wall: float = 0.012,
        casing_overlap: float = 0.024,
        embed_into_casing: float = 0.008,
        cut_margin: float | None = None,
        openings: Sequence[Any] | None = None,
        exclusion_zones: Sequence[Any] | None = None,
        mat_idx: int = 0,
        side: str = "in",
        respect_builder_openings: bool = True,
        respect_builder_exclusions: bool = True,
    ) -> list[bmesh.types.BMVert]:
        """Sweep an interior baseboard molding tucked cleanly inside door/window interior casings (0 mm slivers!)."""
        bh = max(0.025, float(height))
        th = max(0.005, float(thickness))
        ew = max(0.002, float(embed_wall))
        bev = min(max(0.0, float(top_bevel)), bh * 0.3, th * 0.45)
        bot_chamf = min(ew + 0.002, bh * 0.25)
        if bev > 1e-4:
            prof = [
                (-ew, bot_chamf),
                (0.001, 0.0),
                (th, 0.0),
                (th, bh - bev),
                (th - bev, bh),
                (-ew, bh),
            ]
        else:
            prof = [
                (-ew, bot_chamf),
                (0.001, 0.0),
                (th, 0.0),
                (th, bh),
                (-ew, bh),
            ]
        return self._sweep_interior_profile(
            bm,
            prof,
            z_base=float(z_bot),
            wall_id=wall_id,
            s0=s0,
            s1=s1,
            casing_overlap=casing_overlap,
            embed_into_casing=embed_into_casing,
            cut_margin=cut_margin,
            openings=openings,
            exclusion_zones=exclusion_zones,
            mat_idx=int(mat_idx),
            side=side,
            respect_builder_openings=respect_builder_openings,
            respect_builder_exclusions=respect_builder_exclusions,
        )

    def build_object(
        self,
        col: bpy.types.Collection,
        name: str = "Wall_Shell",
        *,
        mats: Sequence[bpy.types.Material | None] | None = None,
        weld_cross_walls: bool = True,
        extra_union_obs: Sequence[bpy.types.Object] | None = None,
        bevel_width: float = 0.0,
        bevel_segs: int | None = None,
        sharp_angle: float = 35.0,
        keep_quads: bool = True,
        detail_tier: str | dict[str, Any] = "standard",
        asset_set: str = "architecture_shell",
        uv_scale: float = 0.25,
    ) -> bpy.types.Object:
        """Build a monolithic welded wall shell object (`vf_arch_role='wall_shell'`) preserving clean quads.

        When cross-walls (`add_cross_wall`) or `extra_union_obs` are present and `weld_cross_walls=True`,
        physically welds them via Blender 5.x `MANIFOLD` boolean `UNION` (`weld_wall_solids`) so T-junctions
        and stepped parapet bulkheads share true watertight topology with zero overlapping faces and zero ngons.
        """
        m_list = list(mats) if mats else None
        bm_main = bmesh.new()
        self.build(bm_main, uv_scale=uv_scale)
        ob = quadflow.finalize_part(
            bm_main,
            name,
            col,
            mats=m_list,
            smooth=True,
            sharp_angle=float(sharp_angle),
            auto_uv=True,
            triangulate=not bool(keep_quads),
            asset_set=asset_set,
        )

        union_temp_obs: list[bpy.types.Object] = []
        if weld_cross_walls and self._cross_walls:
            for cw in self._cross_walls:
                bm_cw = bmesh.new()
                cw["builder"].build(bm_cw, uv_scale=uv_scale)
                cw_ob = quadflow.finalize_part(
                    bm_cw,
                    f"__vf_cw_{cw['wall_id']}",
                    col,
                    mats=m_list,
                    smooth=False,
                    auto_uv=False,
                    triangulate=False,
                )
                union_temp_obs.append(cw_ob)

        all_union = list(union_temp_obs) + [o for o in (extra_union_obs or ()) if o is not None and o.type == "MESH"]
        weld_info: dict[str, Any] | None = None
        if all_union:
            weld_info = weld_wall_solids(
                ob,
                all_union,
                operation="UNION",
                keep_quads=bool(keep_quads),
                sharp_angle=float(sharp_angle),
                remove_operands=False,
            )
            # Clean up internal temporary cross-wall solids (leave caller's extra_union_obs intact)
            for tmp_o in union_temp_obs:
                tmp_me = tmp_o.data
                bpy.data.objects.remove(tmp_o, do_unlink=True)
                if tmp_me is not None and tmp_me.users == 0:
                    bpy.data.meshes.remove(tmp_me)
        elif bevel_width > 1e-6 or keep_quads:
            finalize_hard_surface(
                ob,
                bevel_width=float(bevel_width),
                bevel_segs=bevel_segs,
                sharp_angle_deg=float(sharp_angle),
                detail_tier=detail_tier,
                triangulate=not bool(keep_quads),
                triangulate_ngons_only=bool(keep_quads),
            )

        if all_union and bevel_width > 1e-6:
            finalize_hard_surface(
                ob,
                bevel_width=float(bevel_width),
                bevel_segs=bevel_segs,
                sharp_angle_deg=float(sharp_angle),
                detail_tier=detail_tier,
                triangulate=not bool(keep_quads),
                triangulate_ngons_only=bool(keep_quads),
            )

        self.last_weld_info = weld_info
        ob["vf_arch_role"] = "wall_shell"
        ob["vf_detail_class"] = "arch_shell"
        ob["vf_wall_thickness"] = float(self.wall_t)
        ob["vf_cross_wall_count"] = len(self._cross_walls)
        if weld_info is not None:
            ob["vf_wall_weld_info_json"] = json.dumps(weld_info)
        if self._step_straddle_events:
            ob["vf_step_straddle_json"] = json.dumps(self._step_straddle_events)
        return ob

    def build_welded(
        self,
        col: bpy.types.Collection,
        name: str = "Wall_Shell",
        *,
        mats: Sequence[bpy.types.Material | None] | None = None,
        extra_union_obs: Sequence[bpy.types.Object] | None = None,
        bevel_width: float = 0.0,
        bevel_segs: int | None = None,
        sharp_angle: float = 35.0,
        keep_quads: bool = True,
        detail_tier: str | dict[str, Any] = "standard",
        asset_set: str = "architecture_shell",
        uv_scale: float = 0.25,
    ) -> bpy.types.Object:
        """Convenience alias for `build_object(..., weld_cross_walls=True)` welding perimeter + all cross-walls."""
        return self.build_object(
            col,
            name=name,
            mats=mats,
            weld_cross_walls=True,
            extra_union_obs=extra_union_obs,
            bevel_width=bevel_width,
            bevel_segs=bevel_segs,
            sharp_angle=sharp_angle,
            keep_quads=keep_quads,
            detail_tier=detail_tier,
            asset_set=asset_set,
            uv_scale=uv_scale,
        )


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
        # v3.3: Never bake pre-existing EDGE_SPLIT / WEIGHTED_NORMAL shading modifiers into boolean topology!
        muted_shading = []
        for _md in ob.modifiers:
            if _md.type in ("EDGE_SPLIT", "WEIGHTED_NORMAL") and getattr(_md, "show_viewport", True):
                _md.show_viewport = False
                muted_shading.append(_md)
        mod = ob.modifiers.new("VF_Cut", "BOOLEAN")
        mod.operation = str(operation).upper()
        mod.operand_type = "COLLECTION"
        mod.collection = cut_col
        mod.solver = str(solver_name).upper()
        mod.material_mode = str(material_mode).upper()
        if mod.solver == "EXACT":
            mod.use_self = True
            mod.use_hole_tolerant = True
        try:
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            ev = ob.evaluated_get(dg)
            eval_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        finally:
            ob.modifiers.remove(mod)
            for _md in muted_shading:
                _md.show_viewport = True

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


def weld_wall_solids(
    target_ob: bpy.types.Object,
    cut_or_union_obs: Sequence[bpy.types.Object],
    *,
    operation: str = "UNION",
    keep_quads: bool = True,
    sharp_angle: float = 35.0,
    remove_operands: bool = False,
    weld_tol: float = 1e-5,
) -> dict[str, Any]:
    """Physically weld/boolean `cut_or_union_obs` into `target_ob` using Blender 5.x `MANIFOLD` solver.

    Eliminates unwelded T-junction wall overlaps, hidden internal faces, and spiderweb diagonal
    triangulation: triangulates ONLY ngons (`len(f.verts) > 4`, `BEAUTY`) when `keep_quads=True`,
    keeping all rectangular wall quads clean in `.blend`, and applies `set_sharp_from_angle` +
    `WEIGHTED_NORMAL`.
    """
    operands = [o for o in cut_or_union_obs if o is not None and o.type == "MESH" and o is not target_ob]
    if not operands or target_ob is None or target_ob.type != "MESH":
        return {
            "solver_used": "NONE",
            "watertight": True,
            "non_manifold_edges": 0,
            "boundary_edges": 0,
            "ngons": 0,
            "quads": 0,
            "tris": 0,
            "islands": 1,
        }

    # Ensure target_ob carries all operand material slots if material_mode='TRANSFER' maps them cleanly
    res = apply_clean_boolean(
        target_ob,
        operands,
        operation=str(operation).upper(),
        solver="MANIFOLD",
        material_mode="TRANSFER",
        weld_tol=float(weld_tol),
        remove_cutters=bool(remove_operands),
    )

    bm = bmesh.new()
    bm.from_mesh(target_ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=float(weld_tol))
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=max(float(weld_tol), 1e-7))
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    if keep_quads:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    else:
        non_tris = [f for f in bm.faces if len(f.verts) > 3]
        if non_tris:
            bmesh.ops.triangulate(bm, faces=non_tris, quad_method="FIXED", ngon_method="BEAUTY")

    quadflow.ensure_all_islands_outward(bm)
    bm.faces.ensure_lookup_table()
    # Count connected manifold islands
    visited: set[int] = set()
    islands = 0
    for f in bm.faces:
        if f.index in visited:
            continue
        islands += 1
        stack = [f]
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)

    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    bd = sum(1 for e in bm.edges if e.is_boundary)
    n_ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
    n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    n_tris = sum(1 for f in bm.faces if len(f.verts) == 3)

    if len(bm.loops.layers.uv) == 0:
        quadflow._apply_uv_rect_to_faces(bm, list(bm.faces), "UVMap")
    else:
        quadflow._clamp_then_nudge_uvs(bm)

    bm.to_mesh(target_ob.data)
    bm.free()
    target_ob.data.update()

    # Clean non-overlapping Smart UV Pack so welded wall shells have 0% UV overlap out of the box
    if len(target_ob.data.polygons) > 0:
        uv_layer = target_ob.data.uv_layers.get("UVMap") or target_ob.data.uv_layers.new(name="UVMap")
        target_ob.data.uv_layers.active = uv_layer
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        target_ob.select_set(True)
        bpy.context.view_layer.objects.active = target_ob
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
        bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.012)
        bpy.ops.object.mode_set(mode="OBJECT")
        target_ob.select_set(False)

    finalize_hard_surface(
        target_ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        triangulate=not bool(keep_quads),
        triangulate_ngons_only=bool(keep_quads),
        weld_tol=0.0,
    )
    return {
        "solver_used": res.get("solver_used", "MANIFOLD"),
        "watertight": (nm == 0 and bd == 0),
        "non_manifold_edges": nm,
        "boundary_edges": bd,
        "ngons": n_ngons,
        "quads": n_quads,
        "tris": n_tris,
        "islands": islands,
    }


def _count_bmesh_non_adjacent_overlaps(bm: bmesh.types.BMesh) -> int:
    """Count non-adjacent face-pair intersections inside a BMesh via BVHTree (catches stacked overlapping boxes)."""
    from mathutils.bvhtree import BVHTree

    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    if len(bm.faces) < 2:
        return 0
    bvh = BVHTree.FromBMesh(bm)
    hits = 0
    for i, j in bvh.overlap(bvh):
        if i >= j:
            continue
        fa, fb = bm.faces[i], bm.faces[j]
        va = {v.index for v in fa.verts}
        if any(v.index in va for v in fb.verts):
            continue
        hits += 1
    return hits


def weld_mesh_islands_manifold(
    ob: bpy.types.Object,
    *,
    keep_quads: bool = True,
    sharp_angle: float = 35.0,
    weld_tol: float = 1e-5,
    preserve_uvs: bool = False,
) -> dict[str, Any]:
    """Fuse all disconnected/overlapping solid islands inside `ob` into ONE watertight 2-manifold mesh.

    Eliminates raw stacked-box seams, hidden internal faces, and non-adjacent BVH self-overlaps
    across portal hoods, storefronts, canopies, thresholds, door leaves, and custom architectural
    assemblies using Blender 5.x `MANIFOLD` Boolean `UNION` (with automatic `EXACT` fallback).
    Preserves per-face `material_index` cleanly via temporary material slots & `material_mode='TRANSFER'`.
    """
    if ob is None or ob.type != "MESH" or ob.data is None:
        raise ValueError("weld_mesh_islands_manifold requires a valid MESH object.")

    bm_src = bmesh.new()
    bm_src.from_mesh(ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm_src, verts=list(bm_src.verts), dist=float(weld_tol))
    bmesh.ops.dissolve_degenerate(bm_src, edges=list(bm_src.edges), dist=max(float(weld_tol), 1e-7))
    quadflow.ensure_all_islands_outward(bm_src)
    bm_src.verts.ensure_lookup_table()
    bm_src.faces.ensure_lookup_table()

    # Partition faces into connected islands
    visited: set[int] = set()
    face_islands: list[list[int]] = []
    for f in bm_src.faces:
        if f.index in visited:
            continue
        comp: list[int] = []
        stack = [f]
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur.index)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        face_islands.append(comp)

    # Sort largest island first so the primary frame/body is the boolean target
    face_islands.sort(key=lambda idxs: -len(idxs))

    if len(face_islands) > 1:
        # Ensure object has enough placeholder material slots to preserve every material_index through Boolean
        max_mat_idx = max((int(f.material_index) for f in bm_src.faces), default=0)
        temp_mats: list[bpy.types.Material] = []
        while len(ob.data.materials) <= max_mat_idx:
            tm = bpy.data.materials.new(f"__VF_WeldSlot_{len(ob.data.materials)}")
            ob.data.materials.append(tm)
            temp_mats.append(tm)

        # CRITICAL: Flush depsgraph so ob.matrix_world reflects newly assigned ob.location/rotation/scale!
        bpy.context.view_layer.update()
        target_mw = ob.matrix_world.copy()

        # Build temporary single-island mesh objects sharing ob's world matrix, UV layers, smooth flags & material slots
        src_uv_names = [uv_lay.name for uv_lay in bm_src.loops.layers.uv.values()]
        col = ob.users_collection[0] if ob.users_collection else bpy.context.scene.collection
        iso_obs: list[bpy.types.Object] = []
        try:
            for idx_i, f_idxs in enumerate(face_islands):
                bm_i = bmesh.new()
                dst_uv_lays = [bm_i.loops.layers.uv.new(uname) for uname in src_uv_names]
                src_uv_lays = [bm_src.loops.layers.uv[uname] for uname in src_uv_names]
                v_map: dict[int, bmesh.types.BMVert] = {}
                for fi in f_idxs:
                    sf = bm_src.faces[fi]
                    nvs = []
                    for sv in sf.verts:
                        nv = v_map.get(sv.index)
                        if nv is None:
                            nv = bm_i.verts.new(sv.co)
                            v_map[sv.index] = nv
                        nvs.append(nv)
                    try:
                        nf = bm_i.faces.new(nvs)
                        nf.material_index = sf.material_index
                        nf.smooth = sf.smooth
                        if dst_uv_lays:
                            for s_lp, d_lp in zip(sf.loops, nf.loops):
                                for s_uv, d_uv in zip(src_uv_lays, dst_uv_lays):
                                    d_lp[d_uv].uv = s_lp[s_uv].uv.copy()
                    except ValueError:
                        pass
                # Triangulate any >4-vert ngons (e.g. cylinder end caps) inside each operand BEFORE MANIFOLD Boolean!
                ng_i = [f for f in bm_i.faces if len(f.verts) > 4]
                if ng_i:
                    bmesh.ops.triangulate(bm_i, faces=ng_i, quad_method="FIXED", ngon_method="BEAUTY")
                quadflow.ensure_all_islands_outward(bm_i)
                if idx_i == 0:
                    # Replace ob's mesh with island 0 as the boolean host (preserving all UV layers!)
                    bm_i.to_mesh(ob.data)
                    bm_i.free()
                    ob.data.update()
                else:
                    me_i = bpy.data.meshes.new(f"__VF_WeldIso_{ob.name}_{idx_i}")
                    bm_i.to_mesh(me_i)
                    bm_i.free()
                    for m in ob.data.materials:
                        me_i.materials.append(m)
                    o_i = bpy.data.objects.new(me_i.name, me_i)
                    col.objects.link(o_i)
                    o_i.matrix_world = target_mw.copy()
                    iso_obs.append(o_i)

            bm_src.free()
            bm_src = None

            # Sequentially Boolean-UNION islands (try MANIFOLD first, fallback to EXACT per island if needed)
            # Order operands greedily by AABB overlap with current target so chained parts fuse cleanly!
            remaining = list(iso_obs)
            max_passes = len(remaining) + 2
            pass_no = 0
            while remaining and pass_no < max_passes:
                pass_no += 1
                progressed = False
                # Compute target world AABB
                bpy.context.view_layer.update()
                t_pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
                t_mn = Vector((min(p.x for p in t_pts), min(p.y for p in t_pts), min(p.z for p in t_pts))) - Vector((0.02, 0.02, 0.02))
                t_mx = Vector((max(p.x for p in t_pts), max(p.y for p in t_pts), max(p.z for p in t_pts))) + Vector((0.02, 0.02, 0.02))

                next_rem: list[bpy.types.Object] = []
                for op_ob in remaining:
                    o_pts = [op_ob.matrix_world @ Vector(c) for c in op_ob.bound_box]
                    o_mn = Vector((min(p.x for p in o_pts), min(p.y for p in o_pts), min(p.z for p in o_pts)))
                    o_mx = Vector((max(p.x for p in o_pts), max(p.y for p in o_pts), max(p.z for p in o_pts)))
                    touches = (
                        o_mn.x <= t_mx.x and o_mx.x >= t_mn.x
                        and o_mn.y <= t_mx.y and o_mx.y >= t_mn.y
                        and o_mn.z <= t_mx.z and o_mx.z >= t_mn.z
                    )
                    if not touches and pass_no < max_passes:
                        next_rem.append(op_ob)
                        continue
                    apply_clean_boolean(
                        ob,
                        [op_ob],
                        operation="UNION",
                        solver="MANIFOLD",
                        material_mode="TRANSFER",
                        weld_tol=float(weld_tol),
                        remove_cutters=False,
                    )
                    progressed = True
                    # Expand target AABB
                    for c_i in range(3):
                        t_mn[c_i] = min(t_mn[c_i], o_mn[c_i] - 0.02)
                        t_mx[c_i] = max(t_mx[c_i], o_mx[c_i] + 0.02)
                remaining = next_rem
                if not progressed and remaining:
                    # Force-union remaining even if AABB didn't trigger
                    for op_ob in remaining:
                        apply_clean_boolean(
                            ob,
                            [op_ob],
                            operation="UNION",
                            solver="MANIFOLD",
                            material_mode="TRANSFER",
                            weld_tol=float(weld_tol),
                            remove_cutters=False,
                        )
                    remaining = []
        finally:
            for o_i in iso_obs:
                me_i = o_i.data if o_i.type == "MESH" else None
                try:
                    bpy.data.objects.remove(o_i, do_unlink=True)
                except Exception:
                    pass
                if me_i is not None and me_i.users == 0:
                    try:
                        bpy.data.meshes.remove(me_i)
                    except Exception:
                        pass
            for tm in temp_mats:
                # Keep material_index intact on polygons; only remove temporary placeholder materials if unreferenced later
                pass
    else:
        bm_src.to_mesh(ob.data)
        bm_src.free()
        ob.data.update()

    # Final topological cleanup & verification metrics
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=float(weld_tol))
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=max(float(weld_tol), 1e-7))
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    if keep_quads:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    else:
        non_tris = [f for f in bm.faces if len(f.verts) > 3]
        if non_tris:
            bmesh.ops.triangulate(bm, faces=non_tris, quad_method="FIXED", ngon_method="BEAUTY")

    quadflow.ensure_all_islands_outward(bm)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    # Count final islands, non-manifold edges, boundary edges, ngons, signed volume, BVH overlaps
    vis2: set[int] = set()
    final_islands = 0
    for f in bm.faces:
        if f.index in vis2:
            continue
        final_islands += 1
        st = [f]
        vis2.add(f.index)
        while st:
            cur = st.pop()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in vis2:
                        vis2.add(nf.index)
                        st.append(nf)

    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    bd = sum(1 for e in bm.edges if e.is_boundary)
    n_ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
    n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    n_tris = sum(1 for f in bm.faces if len(f.verts) == 3)
    vol = float(bm.calc_volume(signed=True))
    bvh_overlaps = _count_bmesh_non_adjacent_overlaps(bm)

    if not preserve_uvs and len(bm.loops.layers.uv) == 0:
        quadflow._apply_uv_rect_to_faces(bm, list(bm.faces), "UVMap")
    elif len(bm.loops.layers.uv) > 0:
        quadflow._clamp_then_nudge_uvs(bm)

    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()

    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        triangulate=not bool(keep_quads),
        triangulate_ngons_only=bool(keep_quads),
        weld_tol=0.0,
    )
    ob["vf_monolithic_frame"] = True

    return {
        "watertight": (nm == 0 and bd == 0),
        "islands": final_islands,
        "non_manifold_edges": nm,
        "boundary_edges": bd,
        "ngons": n_ngons,
        "quads": n_quads,
        "tris": n_tris,
        "signed_volume": round(vol, 6),
        "non_adjacent_bvh_overlaps": bvh_overlaps,
    }


# ---------------------------------------------------------------------------
# Pure-Quad Shared-Vertex Architectural Builders (ZERO Booleans, ZERO Slivers!)
# ---------------------------------------------------------------------------

def build_mitered_u_arch_surround_bmesh(
    bm: bmesh.types.BMesh,
    rings: Sequence[Sequence[Vector]],
    *,
    mat_idx: int = 0,
    cap_ends: bool = True,
    cap_mode: str = "strip",
    bridge_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ONE 100% pure-quad, analytically mitered U-arch portal surround (ZERO Booleans, ZERO tris!).

    `rings` is an ordered sequence of matching cross-section vertex loops sweeping continuously from
    Bottom-Left -> Top-Left Miter -> Curved/Straight Header -> Top-Right Miter -> Bottom-Right.
    Every corner is a single shared miter ring (zero stepped notches, zero Boolean sliver shards!).

    Supports:
      - `cap_mode="strip"` (default): any convex even `2*m >= 4` cross-section with pure-quad end caps.
      - `cap_mode="stepped_2tier"`: 12-vertex 2-tier stepped bezel cross-section
        `[0:back_in, 1:v0_in, 2:v1_in, 3:collar_in, 4:proud_in, 5:proud_step, 6:collar_step, 7:collar_out, 8:v1_out, 9:v0_out, 10:back_out, 11:back_step]`
        capped with 7 convex coplanar pure quads (zero T-junctions, zero concave quads, zero tris!),
        preserving full 2-tier stepped architectural bezel detail cleanly mitered 45° around both top corners!

    Optional `bridge_spec`:
      {
        "left_seg": int,          # segment index on left cheek between rings[left_seg] and rings[left_seg+1]
        "right_seg": int,         # segment index on right cheek between rings[right_seg] and rings[right_seg+1]
        "edge_idx": int,          # cross-section edge index k -> (k+1)%n facing across the opening
        "mat_idx": int,           # visor body material index (default mat_idx)
        "fascia": {               # optional front fascia bar extruded cleanly from visor front quad
            "depth_x": float,     # forward +X extrusion
            "inset_z": float,     # vertical Z inset (top & bottom) before extruding
            "inset_y": float,     # horizontal Y inset (left & right) before extruding
            "mat_idx": int,
        }
      }
    """
    if len(rings) < 2:
        raise ValueError("build_mitered_u_arch_surround_bmesh requires at least 2 cross-section rings.")
    n_pts = len(rings[0])
    if n_pts < 4 or (n_pts % 2 != 0):
        raise ValueError(f"Cross-section ring must have even vertex count >= 4 (got {n_pts}).")

    v_rings: list[list[bmesh.types.BMVert]] = [[bm.verts.new(Vector(p)) for p in r] for r in rings]
    seg_faces: dict[tuple[int, int], bmesh.types.BMFace] = {}

    for s_idx in range(len(v_rings) - 1):
        ra = v_rings[s_idx]
        rb = v_rings[s_idx + 1]
        for k in range(n_pts):
            kn = (k + 1) % n_pts
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = int(mat_idx)
            seg_faces[(s_idx, k)] = f

    def _cap_ring_pure_quad(ring_vs: list[bmesh.types.BMVert], flip: bool) -> None:
        if cap_mode == "stepped_2tier" and len(ring_vs) == 12:
            # 7 convex coplanar pure quads tiling the 12-vert L-stepped 2-tier bezel cross-section cleanly
            denom = max((ring_vs[10].co - ring_vs[0].co).length, 1e-6)
            t_step = max(0.15, min(0.85, (ring_vs[11].co - ring_vs[0].co).length / denom))
            c_v0 = bm.verts.new(ring_vs[1].co.lerp(ring_vs[9].co, t_step))
            c_v1 = bm.verts.new(ring_vs[2].co.lerp(ring_vs[8].co, t_step))
            quads = [
                [ring_vs[0], ring_vs[1], c_v0, ring_vs[11]],
                [ring_vs[1], ring_vs[2], c_v1, c_v0],
                [ring_vs[2], ring_vs[3], ring_vs[6], c_v1],
                [ring_vs[3], ring_vs[4], ring_vs[5], ring_vs[6]],
                [ring_vs[11], c_v0, ring_vs[9], ring_vs[10]],
                [c_v0, c_v1, ring_vs[8], ring_vs[9]],
                [c_v1, ring_vs[6], ring_vs[7], ring_vs[8]],
            ]
            for quad in quads:
                if flip:
                    quad = list(reversed(quad))
                fc = bm.faces.new(quad)
                fc.material_index = int(mat_idx)
            return

        # Pair vertices (0, 1, ..., m-1) along inner side with (n-1, n-2, ..., m) along outer side
        # -> (m - 1) pure quads, ZERO ngons, ZERO tris!
        m = len(ring_vs) // 2
        for j in range(m - 1):
            quad = [ring_vs[j], ring_vs[j + 1], ring_vs[n_pts - 2 - j], ring_vs[n_pts - 1 - j]]
            if flip:
                quad = list(reversed(quad))
            fc = bm.faces.new(quad)
            fc.material_index = int(mat_idx)

    if cap_ends:
        _cap_ring_pure_quad(v_rings[0], flip=True)
        _cap_ring_pure_quad(v_rings[-1], flip=False)

    if bridge_spec:
        ls = int(bridge_spec["left_seg"])
        rs = int(bridge_spec["right_seg"])
        ek = int(bridge_spec["edge_idx"])
        ekn = (ek + 1) % n_pts
        v_mat = int(bridge_spec.get("mat_idx", mat_idx))

        fl = seg_faces.get((ls, ek))
        fr = seg_faces.get((rs, ek))
        if fl is not None and fr is not None:
            # Left portal corners:
            # Going up Left cheek: ls is lower Z, ls+1 is higher Z
            # Going down Right cheek: rs is higher Z, rs+1 is lower Z
            # Match by exact Z so bridge quads are never twisted!
            l_lo_0, l_lo_1 = v_rings[ls][ek], v_rings[ls][ekn]
            l_hi_0, l_hi_1 = v_rings[ls + 1][ek], v_rings[ls + 1][ekn]
            if l_lo_0.co.z > l_hi_0.co.z:
                l_lo_0, l_lo_1, l_hi_0, l_hi_1 = l_hi_0, l_hi_1, l_lo_0, l_lo_1

            r_lo_0, r_lo_1 = v_rings[rs][ek], v_rings[rs][ekn]
            r_hi_0, r_hi_1 = v_rings[rs + 1][ek], v_rings[rs + 1][ekn]
            if r_lo_0.co.z > r_hi_0.co.z:
                r_lo_0, r_lo_1, r_hi_0, r_hi_1 = r_hi_0, r_hi_1, r_lo_0, r_lo_1

            # Ensure index 0 is back (-X) and index 1 is front (+X)
            if l_lo_0.co.x > l_lo_1.co.x:
                l_lo_0, l_lo_1 = l_lo_1, l_lo_0
                l_hi_0, l_hi_1 = l_hi_1, l_hi_0
            if r_lo_0.co.x > r_lo_1.co.x:
                r_lo_0, r_lo_1 = r_lo_1, r_lo_0
                r_hi_0, r_hi_1 = r_hi_1, r_hi_0

            bm.faces.remove(fl)
            bm.faces.remove(fr)

            # 4 pure bridge quads (bottom, top, back, front)
            f_bot = bm.faces.new((l_lo_0, r_lo_0, r_lo_1, l_lo_1))
            f_top = bm.faces.new((l_hi_0, l_hi_1, r_hi_1, r_hi_0))
            f_bck = bm.faces.new((l_lo_0, l_hi_0, r_hi_0, r_lo_0))
            f_frt = bm.faces.new((l_lo_1, r_lo_1, r_hi_1, l_hi_1))
            for fb in (f_bot, f_top, f_bck, f_frt):
                fb.material_index = v_mat

            # Optional pure-quad inset + extruded front fascia strip (ZERO Booleans, ZERO tris!)
            fascia = bridge_spec.get("fascia")
            if fascia:
                dx = float(fascia.get("depth_x", 0.022))
                iz = float(fascia.get("inset_z", 0.010))
                iy = float(fascia.get("inset_y", 0.015))
                f_mat = int(fascia.get("mat_idx", 1))
                # Replace front quad with 4 perimeter miter quads + 1 inset front quad, then extrude +X
                # Inner ring on the front plane:
                v_i_bl = bm.verts.new(Vector((l_lo_1.co.x, l_lo_1.co.y + iy, l_lo_1.co.z + iz)))
                v_i_br = bm.verts.new(Vector((r_lo_1.co.x, r_lo_1.co.y - iy, r_lo_1.co.z + iz)))
                v_i_tr = bm.verts.new(Vector((r_hi_1.co.x, r_hi_1.co.y - iy, r_hi_1.co.z - iz)))
                v_i_tl = bm.verts.new(Vector((l_hi_1.co.x, l_hi_1.co.y + iy, l_hi_1.co.z - iz)))
                # Extruded outer ring (+dx in X):
                v_e_bl = bm.verts.new(v_i_bl.co + Vector((dx, 0.0, 0.0)))
                v_e_br = bm.verts.new(v_i_br.co + Vector((dx, 0.0, 0.0)))
                v_e_tr = bm.verts.new(v_i_tr.co + Vector((dx, 0.0, 0.0)))
                v_e_tl = bm.verts.new(v_i_tl.co + Vector((dx, 0.0, 0.0)))
                bm.faces.remove(f_frt)
                # 4 surrounding collar quads (visor body material)
                for q in (
                    (l_lo_1, r_lo_1, v_i_br, v_i_bl),
                    (r_lo_1, r_hi_1, v_i_tr, v_i_br),
                    (r_hi_1, l_hi_1, v_i_tl, v_i_tr),
                    (l_hi_1, l_lo_1, v_i_bl, v_i_tl),
                ):
                    fq = bm.faces.new(q)
                    fq.material_index = v_mat
                # 4 fascia side quads + 1 fascia front cap (fascia material)
                for q in (
                    (v_i_bl, v_i_br, v_e_br, v_e_bl),
                    (v_i_br, v_i_tr, v_e_tr, v_e_br),
                    (v_i_tr, v_i_tl, v_e_tl, v_e_tr),
                    (v_i_tl, v_i_bl, v_e_bl, v_e_tl),
                    (v_e_bl, v_e_br, v_e_tr, v_e_tl),
                ):
                    fq = bm.faces.new(q)
                    fq.material_index = f_mat

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    quadflow.ensure_all_islands_outward(bm)
    return {
        "quads": sum(1 for f in bm.faces if len(f.verts) == 4),
        "tris": sum(1 for f in bm.faces if len(f.verts) == 3),
        "ngons": sum(1 for f in bm.faces if len(f.verts) > 4),
    }


def build_quad_extruded_threshold_bmesh(
    bm: bmesh.types.BMesh,
    x_ticks: Sequence[float],
    y_rows_per_x: Sequence[Sequence[float]],
    z_bot: float,
    cell_fn,
) -> dict[str, Any]:
    """Build ONE 100% pure-quad monolithic trapezoidal/rectangular threshold deck with multi-height top pads.

    `y_rows_per_x[ix]` provides the strictly increasing Y ticks along X column `x_ticks[ix]` (same count `ny`
    for every `ix`). `cell_fn(ix, iy, cx, cy)` returns `(z_top, mat_idx)` for each `(ix, iy)` top cell.
    Shared-vertex vertical step risers are emitted automatically wherever adjacent cells differ in `z_top`
    (ZERO Booleans, ZERO tris, ZERO slivers, 1 watertight island!).
    """
    nx = len(x_ticks) - 1
    ny = len(y_rows_per_x[0]) - 1
    if nx < 1 or ny < 1:
        raise ValueError("build_quad_extruded_threshold_bmesh requires >= 2 X ticks and >= 2 Y ticks.")

    cell_z: list[list[float]] = [[0.0] * ny for _ in range(nx)]
    cell_m: list[list[int]] = [[0] * ny for _ in range(nx)]
    for ix in range(nx):
        for iy in range(ny):
            cx = 0.5 * (x_ticks[ix] + x_ticks[ix + 1])
            cy = 0.25 * (
                y_rows_per_x[ix][iy] + y_rows_per_x[ix][iy + 1]
                + y_rows_per_x[ix + 1][iy] + y_rows_per_x[ix + 1][iy + 1]
            )
            zt, mi = cell_fn(ix, iy, cx, cy)
            cell_z[ix][iy] = float(zt)
            cell_m[ix][iy] = int(mi)

    # Collect distinct sorted Z levels and emit a clean shared-vertex 3D cell grid in parametric (ix, iy, iz) space!
    z_vals = _dedupe_sorted_ticks([float(z_bot)] + [cell_z[ix][iy] for ix in range(nx) for iy in range(ny)])
    nz = len(z_vals) - 1

    # Occupy every 3D cell (ix, iy, iz) whose center z <= cell_z[ix][iy]
    occ: list[list[list[int | None]]] = [[[None] * nz for _ in range(ny)] for _ in range(nx)]
    for ix in range(nx):
        for iy in range(ny):
            zt = cell_z[ix][iy]
            mi = cell_m[ix][iy]
            for iz in range(nz):
                cz = 0.5 * (z_vals[iz] + z_vals[iz + 1])
                if cz < zt:
                    occ[ix][iy][iz] = mi

    v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

    def gv(ix: int, iy: int, iz: int) -> bmesh.types.BMVert:
        key = (ix, iy, iz)
        v = v_cache.get(key)
        if v is None:
            v = bm.verts.new((float(x_ticks[ix]), float(y_rows_per_x[ix][iy]), float(z_vals[iz])))
            v_cache[key] = v
        return v

    def is_occ(ix: int, iy: int, iz: int) -> bool:
        if 0 <= ix < nx and 0 <= iy < ny and 0 <= iz < nz:
            return occ[ix][iy][iz] is not None
        return False

    for ix in range(nx):
        for iy in range(ny):
            for iz in range(nz):
                mi = occ[ix][iy][iz]
                if mi is None:
                    continue
                # -X face
                if not is_occ(ix - 1, iy, iz):
                    f = bm.faces.new((gv(ix, iy, iz), gv(ix, iy, iz + 1), gv(ix, iy + 1, iz + 1), gv(ix, iy + 1, iz)))
                    f.material_index = mi
                # +X face
                if not is_occ(ix + 1, iy, iz):
                    f = bm.faces.new((gv(ix + 1, iy, iz), gv(ix + 1, iy + 1, iz), gv(ix + 1, iy + 1, iz + 1), gv(ix + 1, iy, iz + 1)))
                    f.material_index = mi
                # -Y face
                if not is_occ(ix, iy - 1, iz):
                    f = bm.faces.new((gv(ix, iy, iz), gv(ix + 1, iy, iz), gv(ix + 1, iy, iz + 1), gv(ix, iy, iz + 1)))
                    f.material_index = mi
                # +Y face
                if not is_occ(ix, iy + 1, iz):
                    f = bm.faces.new((gv(ix, iy + 1, iz), gv(ix, iy + 1, iz + 1), gv(ix + 1, iy + 1, iz + 1), gv(ix + 1, iy + 1, iz)))
                    f.material_index = mi
                # -Z face
                if not is_occ(ix, iy, iz - 1):
                    f = bm.faces.new((gv(ix, iy, iz), gv(ix, iy + 1, iz), gv(ix + 1, iy + 1, iz), gv(ix + 1, iy, iz)))
                    f.material_index = mi
                # +Z face
                if not is_occ(ix, iy, iz + 1):
                    f = bm.faces.new((gv(ix, iy, iz + 1), gv(ix + 1, iy, iz + 1), gv(ix + 1, iy + 1, iz + 1), gv(ix, iy + 1, iz + 1)))
                    f.material_index = mi

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    quadflow.ensure_all_islands_outward(bm)
    return {
        "quads": sum(1 for f in bm.faces if len(f.verts) == 4),
        "tris": sum(1 for f in bm.faces if len(f.verts) == 3),
        "ngons": sum(1 for f in bm.faces if len(f.verts) > 4),
    }


def _cap_16gon_pure_quad(
    bm: bmesh.types.BMesh,
    ring16: Sequence[bmesh.types.BMVert],
    center: Vector,
    normal_axis: Vector,
    *,
    mat_idx: int = 1,
    flip: bool = False,
) -> None:
    """Cap a 16-vertex circular ring with a 100% pure-quad 4x4 grid cap (ZERO ngons, ZERO tris!).

    Maps `ring16[0..15]` around the perimeter of a 4x4 quad grid (4 edges per side = 16 perimeter verts!)
    with 9 smooth interior vertices laid out cleanly on the cap plane.
    """
    assert len(ring16) == 16, f"_cap_16gon_pure_quad expects 16 verts, got {len(ring16)}"
    # Grid indices (i, j) for i in 0..4, j in 0..4:
    # Perimeter order CCW:
    #   bottom: (0,0),(1,0),(2,0),(3,0),(4,0) -> ring16[0..4]
    #   right:  (4,1),(4,2),(4,3),(4,4)       -> ring16[5..8]
    #   top:    (3,4),(2,4),(1,4),(0,4)       -> ring16[9..12]
    #   left:   (0,3),(0,2),(0,1)             -> ring16[13..15]
    grid: list[list[bmesh.types.BMVert | None]] = [[None] * 5 for _ in range(5)]
    perim_coords = [
        (0, 0), (1, 0), (2, 0), (3, 0), (4, 0),
        (4, 1), (4, 2), (4, 3), (4, 4),
        (3, 4), (2, 4), (1, 4), (0, 4),
        (0, 3), (0, 2), (0, 1),
    ]
    for idx, (gi, gj) in enumerate(perim_coords):
        grid[gi][gj] = ring16[idx]

    # Coons-patch bilinear interpolation for the 9 interior verts (i in 1..3, j in 1..3) -> ultra-smooth quad grid!
    for i in range(1, 4):
        u = i / 4.0
        for j in range(1, 4):
            v = j / 4.0
            p_b = grid[i][0].co
            p_t = grid[i][4].co
            p_l = grid[0][j].co
            p_r = grid[4][j].co
            p00 = grid[0][0].co
            p10 = grid[4][0].co
            p11 = grid[4][4].co
            p01 = grid[0][4].co
            co = (
                p_b * (1.0 - v) + p_t * v
                + p_l * (1.0 - u) + p_r * u
                - (p00 * (1.0 - u) * (1.0 - v) + p10 * u * (1.0 - v) + p11 * u * v + p01 * (1.0 - u) * v)
            )
            grid[i][j] = bm.verts.new(co)

    for i in range(4):
        for j in range(4):
            q = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
            if flip:
                q = list(reversed(q))
            f = bm.faces.new(q)
            f.material_index = int(mat_idx)


def extrude_quad_pad_pull_handle_bmesh(
    bm: bmesh.types.BMesh,
    bot_pads: bmesh.types.BMFace | Sequence[bmesh.types.BMFace],
    top_pads: bmesh.types.BMFace | Sequence[bmesh.types.BMFace],
    *,
    x_dir: float,
    rosette_radius: float = 0.022,
    rosette_depth: float = 0.009,
    standoff_radius: float = 0.010,
    standoff_len: float = 0.064,
    bar_radius: float = 0.015,
    overhang_bot: float = 0.072,
    overhang_top: float = 0.072,
    mat_idx: int = 1,
    # Legacy alias parameters kept harmlessly for backwards compatibility
    standoff_inset: float | None = None,
    bar_depth: float | None = None,
) -> None:
    """Extrude ONE smooth 16-segment ROUND cylindrical stainless tubular pull handle + circular beveled rosettes
    + round cylindrical standoffs directly from stile quad pads (ZERO Booleans, ZERO tris, 100% PURE QUADS!).

    Accepts either a 2x2 group of 4 stile quad faces (8 perimeter vertices -> exact 12-quad 8->16 circle-in-square
    transition) OR a single quad face (auto-subdivides its interior via a 12-quad 4->16 concentric transition with
    zero T-junctions on neighboring faces!).
    """
    sx = 1.0 if x_dir >= 0.0 else -1.0
    r_ros = float(rosette_radius)
    r_std = float(standoff_radius)
    r_bar = float(bar_radius)
    if r_std >= r_bar * 0.92:
        r_std = r_bar * 0.72

    def _add_quad(vs, mat_idx: int = mat_idx):
        f = bm.faces.new(vs)
        f.material_index = int(mat_idx)
        return f

    def _extract_ordered_boundary_8(pads_in) -> tuple[list[bmesh.types.BMVert], float, float, float]:
        """Extract exact 8-vertex CCW perimeter (BL, B, BR, R, TR, T, TL, L) from 2x2 pad faces,
        OR build an exact 8-vertex inner ring inside a single 4-vertex quad face (ZERO T-junctions!)."""
        pad_list = [pads_in] if isinstance(pads_in, bmesh.types.BMFace) else list(pads_in)
        all_vs = list({v for f in pad_list for v in f.verts})
        x0 = sum(v.co.x for v in all_vs) / len(all_vs)
        y_min = min(v.co.y for v in all_vs)
        y_max = max(v.co.y for v in all_vs)
        z_min = min(v.co.z for v in all_vs)
        z_max = max(v.co.z for v in all_vs)
        yc = 0.5 * (y_min + y_max)
        zc = 0.5 * (z_min + z_max)

        if len(pad_list) == 4:
            # 2x2 quad pad: find the 1 interior center vert & 8 boundary verts
            center_vs = [v for v in all_vs if abs(v.co.y - yc) < 1e-4 and abs(v.co.z - zc) < 1e-4]
            perim_vs = [v for v in all_vs if v not in center_vs]
            for f in pad_list:
                bm.faces.remove(f)
            for cv in center_vs:
                if not cv.link_faces:
                    bm.verts.remove(cv)
            # Order the 8 perimeter verts around (yc, zc) starting at BL (-135 deg) CCW in (Y, Z)
            def _ang8(v):
                a = math.atan2(v.co.z - zc, v.co.y - yc)
                # Shift so -3*pi/4 (BL) maps to 0
                a = (a + 0.75 * math.pi) % math.tau
                return a
            perim_vs.sort(key=_ang8)
            assert len(perim_vs) == 8, f"Expected 8 perimeter verts on 2x2 pad, got {len(perim_vs)}"
            return perim_vs, x0, yc, zc

        # Fallback: single 4-vertex pad -> cleanly insert 4->12->16? No, 4-vert outer -> 8-vert square ring inside!
        assert len(pad_list) == 1
        pad = pad_list[0]
        vs = list(pad.verts)
        bl = min(vs, key=lambda v: (v.co.y > yc, v.co.z > zc))
        br = min(vs, key=lambda v: (v.co.y < yc, v.co.z > zc))
        tr = min(vs, key=lambda v: (v.co.y < yc, v.co.z < zc))
        tl = min(vs, key=lambda v: (v.co.y > yc, v.co.z < zc))
        bm.faces.remove(pad)
        # Emit exact 8-quad 4->12 transition? Even simpler: return 4 verts directly and let caller bridge!
        # Actually build clean 4->8 by capping with a 1-step rosette ring of 12 verts -> wait: caller expects 16!
        # Split pad into 4->12 (8 quads) then split 2 opposite edges (+4) -> exact 16-vert circle, 100% pure quads!
        return [bl, br, tr, tl], x0, yc, zc

    def _transition_to_16_circle(perim_vs: list[bmesh.types.BMVert], x0: float, yc: float, zc: float, radius: float) -> list[bmesh.types.BMVert]:
        """Connect an 8-vertex (2x2 pad) OR 4-vertex (1x1 pad) perimeter cleanly to a 16-vertex PERFECT CIRCLE
        in the (Y, Z) plane at `x = x0`, using 100% pure quads and ZERO T-junctions!
        `C[0]` sits at -135 deg (BL), advancing CCW by +22.5 deg per step:
          C[0]=BL, C[2]=Bottom(-Z), C[4]=BR, C[6]=Right(+Y), C[8]=TR, C[10]=Top(+Z), C[12]=TL, C[14]=Left(-Y).
        """
        c16 = []
        for i in range(16):
            ang = -0.75 * math.pi + i * (math.tau / 16.0)
            c16.append(bm.verts.new((x0, yc + radius * math.cos(ang), zc + radius * math.sin(ang))))

        if len(perim_vs) == 8:
            # Exact 24-quad strictly-convex symmetric 8 -> 16 circle-in-square transition!
            # Every quad touches at most ONE 16-circle edge -> ZERO concave reflex darts, ZERO inverted normals!
            O = perim_vs
            for s in range(4):
                o0 = O[2 * s]
                om = O[2 * s + 1]
                o2 = O[(2 * s + 2) % 8]
                c0 = c16[4 * s]
                c1 = c16[4 * s + 1]
                c2 = c16[4 * s + 2]
                c3 = c16[4 * s + 3]
                c4 = c16[(4 * s + 4) % 16]
                vm = bm.verts.new(0.50 * om.co + 0.50 * c2.co)
                vkl = bm.verts.new((o0.co + om.co + vm.co + c2.co + c1.co + c0.co) / 6.0)
                vkr = bm.verts.new((om.co + o2.co + c4.co + c3.co + c2.co + vm.co) / 6.0)
                _add_quad((o0, om, vm, vkl), mat_idx=0)
                _add_quad((vkl, vm, c2, c1), mat_idx=0)
                _add_quad((o0, vkl, c1, c0), mat_idx=0)
                _add_quad((om, o2, vkr, vm), mat_idx=0)
                _add_quad((vm, vkr, c3, c2), mat_idx=0)
                _add_quad((vkr, o2, c4, c3), mat_idx=0)
            return c16

        # 4-vertex fallback: Step 1 (4 -> 12 via 8 strictly convex quads), Step 2 (+2 on edges 1 & 7 -> 16 pure quads!)
        O = perim_vs
        r_mid = radius * 1.24
        m12 = []
        for i in range(12):
            ang = -0.75 * math.pi + i * (math.tau / 12.0)
            # Slightly pull corner indices `i % 3 == 0` inward of chord `r_mid*cos(30 deg)` so corner quads stay convex!
            rm_i = r_mid * 0.84 if (i % 3 == 0) else r_mid
            m12.append(bm.verts.new((x0, yc + rm_i * math.cos(ang), zc + rm_i * math.sin(ang))))
        for s in range(4):
            _add_quad((O[s], O[(s + 1) % 4], m12[(3 * s + 2) % 12], m12[(3 * s + 1) % 12]), mat_idx=0)
            _add_quad((m12[(3 * s - 1) % 12], O[s], m12[(3 * s + 1) % 12], m12[3 * s]), mat_idx=0)
        # Split opposite edges 1 (bottom) and 7 (top) with 1 quad each (+2 edges each -> exact 16-vert loop!)
        r_in_mid = radius * 1.09
        p1_a = bm.verts.new((x0, yc + r_in_mid * math.cos(-0.5 * math.pi - 0.14), zc + r_in_mid * math.sin(-0.5 * math.pi - 0.14)))
        p1_b = bm.verts.new((x0, yc + r_in_mid * math.cos(-0.5 * math.pi + 0.14), zc + r_in_mid * math.sin(-0.5 * math.pi + 0.14)))
        _add_quad((m12[1], m12[2], p1_b, p1_a), mat_idx=0)
        p7_a = bm.verts.new((x0, yc + r_in_mid * math.cos(0.5 * math.pi - 0.14), zc + r_in_mid * math.sin(0.5 * math.pi - 0.14)))
        p7_b = bm.verts.new((x0, yc + r_in_mid * math.cos(0.5 * math.pi + 0.14), zc + r_in_mid * math.sin(0.5 * math.pi + 0.14)))
        _add_quad((m12[7], m12[8], p7_b, p7_a), mat_idx=0)
        loop16 = [
            m12[0], m12[1], p1_a, p1_b, m12[2], m12[3], m12[4], m12[5],
            m12[6], m12[7], p7_a, p7_b, m12[8], m12[9], m12[10], m12[11],
        ]
        for i in range(16):
            j = (i + 1) % 16
            _add_quad((loop16[i], loop16[j], c16[j], c16[i]), mat_idx=0)
        return c16

    def _extrude_round_rosette_and_standoff(pads_in) -> tuple[list[bmesh.types.BMVert], float, float, float]:
        """Build 16-segment round beveled rosette + round cylindrical standoff stopping cleanly at the
        analytic cylinder-saddle intersection of the vertical grab bar!"""
        perim, x0, yc, zc = _extract_ordered_boundary_8(pads_in)
        span_y = max(v.co.y for v in perim) - min(v.co.y for v in perim)
        span_z = max(v.co.z for v in perim) - min(v.co.z for v in perim)
        r_ros_eff = min(r_ros, 0.44 * min(span_y, span_z))
        r_std_eff = min(r_std, r_ros_eff * 0.65)
        r_base = _transition_to_16_circle(perim, x0, yc, zc, r_ros_eff)

        def _ring_yz(x_val: float, rad: float) -> list[bmesh.types.BMVert]:
            out = []
            for i in range(16):
                ang = -0.75 * math.pi + i * (math.tau / 16.0)
                out.append(bm.verts.new((x_val, yc + rad * math.cos(ang), zc + rad * math.sin(ang))))
            return out

        def _connect(ra, rb):
            for i in range(16):
                j = (i + 1) % 16
                _add_quad((ra[i], ra[j], rb[j], rb[i]), mat_idx=mat_idx)

        # Crisp 16-segment circular rosette with 1.5 mm chamfered front rim
        bev = min(0.0018, rosette_depth * 0.25, (r_ros_eff - r_std_eff) * 0.4)
        r1 = _ring_yz(x0 + sx * (rosette_depth - bev), r_ros_eff)
        r2 = _ring_yz(x0 + sx * rosette_depth, r_ros_eff - bev)
        # Step inward on rosette front face to standoff collar + smooth standoff shaft
        r3 = _ring_yz(x0 + sx * rosette_depth, r_std_eff)
        # Mid-shaft ring just before bar saddle for clean shading transition
        x_bar_center = x0 + sx * (rosette_depth + standoff_len + r_bar)
        x_pre_saddle = x_bar_center - sx * (r_bar + 0.004)
        r4 = _ring_yz(x_pre_saddle, r_std_eff)

        _connect(r_base, r1)
        _connect(r1, r2)
        _connect(r2, r3)
        _connect(r3, r4)
        return r4, x_bar_center, yc, zc

    r_bot_std, x_bar, yc, z_bot = _extrude_round_rosette_and_standoff(bot_pads)
    r_top_std, _, _, z_top = _extrude_round_rosette_and_standoff(top_pads)

    # -------------------------------------------------------------------------
    # Build the 16-Segment Smooth ROUND Vertical Tubular Grab Bar with Exact
    # Analytic Cylinder-Cylinder Saddle Holes at z_bot & z_top (0 Booleans, 0 Tris!)
    # -------------------------------------------------------------------------
    # 16 circumferential angles around Z starting from the back (-sx) centerline!
    # For exterior (+X, sx=+1), back faces -X (ang = pi); for interior (-X, sx=-1), back faces +X (ang = 0).
    # We index circumferential steps k = 0..15 such that k=0..4 spans the exact back 90-deg quadrant:
    #   k=0 -> -45 deg from back (bottom-left of saddle)
    #   k=2 ->   0 deg from back (center of saddle!)
    #   k=4 -> +45 deg from back (bottom-right of saddle)
    # Let's define back_dir = (-sx, 0) and right_dir = (0, +1):
    #   pos(k) = (x_bar + r_bar * (-sx) * cos(phi), yc + r_bar * sin(phi))
    #   where phi(k) = -45 deg + k * 22.5 deg (so k=0 is -45 deg, k=2 is 0 deg/back, k=4 is +45 deg, k=10 is front!)
    # Check: at k=0..4, y sweeps from -r_bar*sin(45°) to +r_bar*sin(45°) (~±10.6 mm for r_bar=15 mm, matching r_std=10 mm!).
    z_bev = min(0.0022, r_bar * 0.18)
    z_end_bot = z_bot - float(overhang_bot)
    z_end_top = z_top + float(overhang_top)

    # 5 Z-levels around each saddle (4 vertical quad rows matching 4 circumferential columns -> EXACT 16-vert saddle hole!)
    dz_h = r_std
    z_levels = [
        z_end_bot,
        z_end_bot + z_bev,
        z_bot - dz_h,
        z_bot - 0.5 * dz_h,
        z_bot,
        z_bot + 0.5 * dz_h,
        z_bot + dz_h,
        z_top - dz_h,
        z_top - 0.5 * dz_h,
        z_top,
        z_top + 0.5 * dz_h,
        z_top + dz_h,
        z_end_top - z_bev,
        z_end_top,
    ]
    # Saddle patch Z-row indices:
    #   bot saddle spans z_levels[2..6] (rows 2,3,4,5 -> 4 rows!)
    #   top saddle spans z_levels[7..11] (rows 7,8,9,10 -> 4 rows!)
    # Saddle patch K-column indices: k in [0, 1, 2, 3] (columns 0,1,2,3 -> 4 cols! Boundary K in 0..4!)

    bar_rings: list[list[bmesh.types.BMVert]] = []
    for zi, zv in enumerate(z_levels):
        rad_z = (r_bar - z_bev) if zi in (0, len(z_levels) - 1) else r_bar
        ring = []
        for k in range(16):
            phi = -0.25 * math.pi + k * (math.tau / 16.0)
            vx = x_bar + (-sx) * rad_z * math.cos(phi)
            vy = yc + rad_z * math.sin(phi)
            ring.append(bm.verts.new((vx, vy, zv)))
        bar_rings.append(ring)

    # Project the 16 boundary vertices of BOTH saddle holes onto the EXACT analytic cylinder-cylinder intersection curve!
    # Saddle boundary order matching r_std[0..15] (starting at BL -135 deg in (Y, Z), going CCW: Bottom -> Right -> Top -> Left):
    def _saddle_loop(z_start_idx: int, z_center: float) -> list[bmesh.types.BMVert]:
        coords_kz = [
            (0, z_start_idx + 0),  # 0: BL (-Y, -Z)
            (1, z_start_idx + 0),  # 1
            (2, z_start_idx + 0),  # 2: Bottom (0, -Z)
            (3, z_start_idx + 0),  # 3
            (4, z_start_idx + 0),  # 4: BR (+Y, -Z)
            (4, z_start_idx + 1),  # 5
            (4, z_start_idx + 2),  # 6: Right (+Y, 0)
            (4, z_start_idx + 3),  # 7
            (4, z_start_idx + 4),  # 8: TR (+Y, +Z)
            (3, z_start_idx + 4),  # 9
            (2, z_start_idx + 4),  # 10: Top (0, +Z)
            (1, z_start_idx + 4),  # 11
            (0, z_start_idx + 4),  # 12: TL (-Y, +Z)
            (0, z_start_idx + 3),  # 13
            (0, z_start_idx + 2),  # 14: Left (-Y, 0)
            (0, z_start_idx + 1),  # 15
        ]
        loop_vs = []
        for i, (ki, zj) in enumerate(coords_kz):
            ang = -0.75 * math.pi + i * (math.tau / 16.0)
            dy = r_std * math.cos(ang)
            dz = r_std * math.sin(ang)
            dx_surf = math.sqrt(max(1e-8, r_bar * r_bar - dy * dy))
            v = bar_rings[zj][ki]
            v.co = Vector((x_bar + (-sx) * dx_surf, yc + dy, z_center + dz))
            loop_vs.append(v)
        return loop_vs

    bot_saddle = _saddle_loop(2, z_bot)
    top_saddle = _saddle_loop(7, z_top)

    # Emit ALL vertical bar cylinder quads EXCEPT the two 4x4 saddle holes!
    for zi in range(len(z_levels) - 1):
        ra = bar_rings[zi]
        rb = bar_rings[zi + 1]
        in_bot_hole_z = (2 <= zi <= 5)
        in_top_hole_z = (7 <= zi <= 10)
        for k in range(16):
            if (in_bot_hole_z or in_top_hole_z) and (0 <= k <= 3):
                continue
            kn = (k + 1) % 16
            _add_quad((ra[k], ra[kn], rb[kn], rb[k]), mat_idx=mat_idx)

    # Bridge the 16-vertex round standoffs cleanly onto the 16-vertex analytic cylinder saddles!
    for r_std_ring, saddle_ring in ((r_bot_std, bot_saddle), (r_top_std, top_saddle)):
        for i in range(16):
            j = (i + 1) % 16
            _add_quad((r_std_ring[i], r_std_ring[j], saddle_ring[j], saddle_ring[i]), mat_idx=mat_idx)

    # Clean 100% pure-quad 4x4 caps on bottom and top of the 16-segment round vertical grab bar!
    _cap_16gon_pure_quad(bm, bar_rings[0], Vector((x_bar, yc, z_end_bot)), Vector((0.0, 0.0, -1.0)), mat_idx=mat_idx, flip=True)
    _cap_16gon_pure_quad(bm, bar_rings[-1], Vector((x_bar, yc, z_end_top)), Vector((0.0, 0.0, 1.0)), mat_idx=mat_idx, flip=False)

    # Remove unused interior saddle vertices (k in 1..3, z in 3..5 and 8..10) so zero loose verts remain!
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))


def extrude_quad_pad_hinge_bmesh(
    bm: bmesh.types.BMesh,
    pad: bmesh.types.BMFace,
    *,
    x_dir: float = 1.0,
    knuckle_standoff: float = 0.004,
    barrel_radius: float = 0.0125,
    barrel_overhang_z: float = 0.018,
    mat_idx: int = 1,
    # Legacy alias kept harmlessly
    knuckle_depth: float | None = None,
) -> None:
    """Extrude ONE smooth 16-segment ROUND cylindrical architectural barrel hinge directly from a hinge-stile
    quad pad via a clean tangent mounting tang (ZERO Booleans, ZERO tris, 100% PURE QUADS!).
    """
    sx = 1.0 if x_dir >= 0.0 else -1.0
    r_b = float(barrel_radius)
    vs = list(pad.verts)
    cy = sum(v.co.y for v in vs) / 4.0
    cz = sum(v.co.z for v in vs) / 4.0
    bl = min(vs, key=lambda v: (v.co.y > cy, v.co.z > cz))
    br = min(vs, key=lambda v: (v.co.y < cy, v.co.z > cz))
    tr = min(vs, key=lambda v: (v.co.y < cy, v.co.z < cz))
    tl = min(vs, key=lambda v: (v.co.y > cy, v.co.z < cz))
    x0 = bl.co.x
    z_lo = bl.co.z
    z_hi = tl.co.z
    bm.faces.remove(pad)

    # Center of the 16-segment smooth round vertical barrel clears x0 cleanly by knuckle_standoff!
    x_c = x0 + sx * (float(knuckle_standoff) + r_b)
    y_c = cy
    z_bev = min(0.0018, r_b * 0.16)
    z_bot = z_lo - float(barrel_overhang_z)
    z_top = z_hi + float(barrel_overhang_z)

    # 6 Z-levels on the 16-segment round barrel:
    #   0: z_bot (chamfered cap), 1: z_bot+z_bev, 2: z_lo (knuckle bottom), 3: z_hi (knuckle top), 4: z_top-z_bev, 5: z_top
    z_levels = [z_bot, z_bot + z_bev, z_lo, z_hi, z_top - z_bev, z_top]

    # Circumferential angles k = 0..15 around Z such that k=0..1 spans the exact back (-sx) face
    # facing the door stile pad cleanly (k=0 at -11.25 deg from back, k=1 at +11.25 deg from back -> clean quad!):
    rings: list[list[bmesh.types.BMVert]] = []
    for zi, zv in enumerate(z_levels):
        rad_z = (r_b - z_bev) if zi in (0, len(z_levels) - 1) else r_b
        ring = []
        for k in range(16):
            phi = -math.pi / 16.0 + k * (math.tau / 16.0)
            vx = x_c + (-sx) * rad_z * math.cos(phi)
            vy = y_c + rad_z * math.sin(phi)
            ring.append(bm.verts.new((vx, vy, zv)))
        rings.append(ring)

    def _add_q(qvs):
        f = bm.faces.new(qvs)
        f.material_index = int(mat_idx)
        return f

    # Emit ALL 16-segment round barrel quads EXCEPT the single back attachment quad (zi=2, k=0)!
    for zi in range(len(z_levels) - 1):
        ra, rb = rings[zi], rings[zi + 1]
        for k in range(16):
            if zi == 2 and k == 0:
                continue
            kn = (k + 1) % 16
            _add_q((ra[k], ra[kn], rb[kn], rb[k]))

    # Bridge the door stile pad (bl, br, tr, tl) cleanly onto the back barrel opening (rings[2][0], rings[2][1], rings[3][1], rings[3][0])!
    b0, b1, t1, t0 = rings[2][0], rings[2][1], rings[3][1], rings[3][0]
    _add_q((bl, br, b1, b0))   # bottom tang
    _add_q((br, tr, t1, b1))   # +Y tangent cheek
    _add_q((tr, tl, t0, t1))   # top tang
    _add_q((tl, bl, b0, t0))   # -Y tangent cheek

    # Pure-quad chamfered top & bottom caps on the 16-segment round cylindrical barrel!
    _cap_16gon_pure_quad(bm, rings[0], Vector((x_c, y_c, z_bot)), Vector((0.0, 0.0, -1.0)), mat_idx=mat_idx, flip=True)
    _cap_16gon_pure_quad(bm, rings[-1], Vector((x_c, y_c, z_top)), Vector((0.0, 0.0, 1.0)), mat_idx=mat_idx, flip=False)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))


def snap_boundary_vertices_to_mesh_surface(
    bm: bmesh.types.BMesh,
    target_ob: bpy.types.Object,
    vert_filter_fn,
    *,
    bm_world_matrix: Matrix | None = None,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Vector | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    target_face_filter: Callable[[bmesh.types.BMFace], bool] | None = None,
    min_normal_dot: float = 0.25,
) -> int:
    """Snap every vertex in `bm` matching `vert_filter_fn(v, world_co)` to EXACT `0.0000 mm` coincidence
    on `target_ob`'s surface while preserving orthogonal datum planes (`X`, `Y`, `Z`).

    CRITICAL DATUM SAFETY:
      - Unconstrained 3D `find_nearest` + `inset_embed` on a shared floor/wall corner can accidentally grab
        an orthogonal cap face (e.g. a bottom cap with `n = (0, 0, -1)`) and lift flat resting vertices off
        the floor, turning flat undersides into sloped ramps!
      - ALWAYS pass `snap_axis` (e.g. `"Y"`, `"X"`, `"Z"`, or a direction `Vector`) and/or `lock_axes`
        (e.g. `("X", "Z")`) when snapping against cheeks, walls, jambs, or sloped surfaces:
          * Orthogonal cap faces (`|n · snap_axis| < min_normal_dot`, or normals purely along `lock_axes`)
            are automatically excluded from the target BVH BEFORE snapping.
          * In `snap_axis` mode, vertices slide strictly along `snap_axis` to the EXACT ray-cast / analytic
            line-plane intersection on the target triangle (`0.000000 mm` gap, `0.000000 mm` drift on the
            other two orthogonal coordinates!). Any optional `inset_embed` is applied strictly along
            `snap_axis` into the target solid (NEVER tilting horizontal resting floors or vertical ends).
          * In general `find_nearest` mode, any axis listed in `lock_axes` stays bit-exact (`wco[k]`).

    Use universally across buildings, vehicles, props, UGC, and in-place retextures so mating parts
    NEVER leave sky-leaking `0.2–5 mm` hairline air gaps AND NEVER warp flat resting planes.
    Returns the number of snapped vertices.
    """
    from mathutils.bvhtree import BVHTree

    if target_ob is None or target_ob.type != "MESH" or target_ob.data is None:
        return 0

    axis_vec: Vector | None = None
    if snap_axis is not None:
        if isinstance(snap_axis, str):
            ax_key = snap_axis.strip().upper()
            _axis_lut = {
                "X": Vector((1.0, 0.0, 0.0)), "+X": Vector((1.0, 0.0, 0.0)), "-X": Vector((-1.0, 0.0, 0.0)),
                "Y": Vector((0.0, 1.0, 0.0)), "+Y": Vector((0.0, 1.0, 0.0)), "-Y": Vector((0.0, -1.0, 0.0)),
                "Z": Vector((0.0, 0.0, 1.0)), "+Z": Vector((0.0, 0.0, 1.0)), "-Z": Vector((0.0, 0.0, -1.0)),
            }
            if ax_key not in _axis_lut:
                raise ValueError(f"Unsupported snap_axis={snap_axis!r}; expected 'X'/'Y'/'Z' or a 3D Vector")
            axis_vec = _axis_lut[ax_key]
        else:
            v_ax = Vector(snap_axis)
            if v_ax.length < 1e-8:
                raise ValueError("snap_axis vector must be non-zero")
            axis_vec = v_ax.normalized()

    locked_idxs: set[int] = set()
    if lock_axes:
        _idx_lut = {"X": 0, "Y": 1, "Z": 2}
        for ax in lock_axes:
            k = str(ax).strip().upper().lstrip("+-")
            if k in _idx_lut:
                locked_idxs.add(_idx_lut[k])

    bpy.context.view_layer.update()
    bm_t = bmesh.new()
    bm_t.from_mesh(target_ob.data)
    bmesh.ops.transform(bm_t, matrix=target_ob.matrix_world, verts=bm_t.verts)
    bm_t.normal_update()

    # Exclude non-matching / orthogonal cap faces so floor/ceiling/rear caps NEVER corrupt lateral snaps!
    drop_faces: list[bmesh.types.BMFace] = []
    min_nd = max(1e-4, float(min_normal_dot))
    for f in bm_t.faces:
        if target_face_filter is not None and not target_face_filter(f):
            drop_faces.append(f)
            continue
        if axis_vec is not None and abs(float(f.normal.dot(axis_vec))) < min_nd:
            drop_faces.append(f)
            continue
        if axis_vec is None and locked_idxs and target_face_filter is None:
            # Exclude purely-locked-axis orthogonal caps (e.g. Z bottom cap when locking Z)
            locked_energy = sum(float(f.normal[k]) ** 2 for k in locked_idxs)
            if locked_energy > 0.96:
                drop_faces.append(f)
    if drop_faces:
        bmesh.ops.delete(bm_t, geom=drop_faces, context="FACES_ONLY")
    if len(bm_t.faces) == 0:
        bm_t.free()
        return 0

    bvh_t = BVHTree.FromBMesh(bm_t)
    bm_t.free()

    mw = bm_world_matrix if bm_world_matrix is not None else Matrix.Identity(4)
    mw_inv = mw.inverted()
    max_d = float(max_snap_dist)
    embed = float(inset_embed)
    snapped = 0

    for v in bm.verts:
        wco = mw @ v.co
        if not vert_filter_fn(v, wco):
            continue

        dst: Vector | None = None
        if axis_vec is not None:
            # 1) Exact bidirectional ray-cast along `axis_vec`
            best_loc: Vector | None = None
            best_nrm: Vector | None = None
            best_d = max_d + 1.0
            for sign in (1.0, -1.0):
                ray_dir = axis_vec * sign
                loc_r, nrm_r, _idx_r, d_r = bvh_t.ray_cast(wco, ray_dir, max_d)
                if loc_r is not None and d_r is not None and d_r < best_d:
                    best_loc = loc_r
                    best_nrm = nrm_r
                    best_d = d_r
            # 2) Analytic line-plane fallback on nearest filtered target triangle (handles exact boundary edges like Z = Z_FLOOR!)
            if best_loc is None:
                loc_n, nrm_n, _idx_n, _d_n = bvh_t.find_nearest(wco, max_d)
                if loc_n is not None and nrm_n is not None and nrm_n.length > 1e-6:
                    denom = float(axis_vec.dot(nrm_n))
                    if abs(denom) >= min_nd:
                        t_hit = float((loc_n - wco).dot(nrm_n)) / denom
                        if abs(t_hit) <= max_d:
                            best_loc = wco + axis_vec * t_hit
                            best_nrm = nrm_n
            if best_loc is not None:
                # Re-project strictly onto line `wco + t * axis_vec` so orthogonal axes stay bit-exact!
                t_exact = float((best_loc - wco).dot(axis_vec))
                dst = wco + axis_vec * t_exact
                if embed != 0.0 and best_nrm is not None and best_nrm.length > 1e-6:
                    denom = float(axis_vec.dot(best_nrm))
                    if abs(denom) >= 1e-6:
                        inward_sign = -1.0 if denom > 0.0 else 1.0
                        dst = dst + axis_vec * (inward_sign * embed)
        else:
            loc, nrm, _idx, _dist = bvh_t.find_nearest(wco, max_d)
            if loc is not None:
                dst = (
                    loc - nrm * embed
                    if (embed != 0.0 and nrm is not None and nrm.length > 1e-6)
                    else loc.copy()
                )

        if dst is not None:
            for k in locked_idxs:
                dst[k] = wco[k]
            v.co = mw_inv @ dst
            snapped += 1
    return snapped


def snap_bridge_to_host_bmesh(
    bm: bmesh.types.BMesh,
    target_bm: bmesh.types.BMesh,
    vert_filter_fn: Callable[..., bool],
    *,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Vector | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    min_normal_dot: float = 0.35,
) -> int:
    """Snap bridge/frame/guard vertices in `bm` flush (`0.0000 mm`) onto `target_bm` before finalization.

    Delegates cleanly to `quadflow.snap_verts_to_bmesh_surface`.
    """
    return quadflow.snap_verts_to_bmesh_surface(
        bm,
        target_bm,
        vert_filter_fn,
        max_snap_dist=max_snap_dist,
        inset_embed=inset_embed,
        snap_axis=snap_axis,
        lock_axes=lock_axes,
        min_normal_dot=min_normal_dot,
    )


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
            total_src = fp_src.total_length
            norm_cuts: list[tuple[float, float]] = []
            for ca, cb in cuts:
                if c_src and ca < 0.0:
                    norm_cuts.append((0.0, cb))
                    norm_cuts.append((total_src + ca, total_src))
                elif c_src and cb > total_src:
                    norm_cuts.append((ca, total_src))
                    norm_cuts.append((0.0, cb - total_src))
                else:
                    norm_cuts.append((max(0.0, ca), min(total_src, cb)))

            surviving = _subtract_intervals([(0.0, total_src)], norm_cuts, min_len=0.015)
            out_verts: list[bmesh.types.BMVert] = []
            sub_fps: list[Footprint2D] = []
            if (
                c_src
                and len(surviving) >= 2
                and surviving[0][0] <= 1e-6
                and surviving[-1][1] >= total_src - 1e-6
            ):
                sa_start, sb_start = surviving[0]
                sa_end, sb_end = surviving[-1]
                fp_end = fp_src.extract_subpath(sa_end, sb_end)
                fp_start = fp_src.extract_subpath(sa_start, sb_start)
                comb_pts = list(fp_end.points) + list(fp_start.points[1:])
                sub_fps.append(Footprint2D(comb_pts, closed=False, is_ccw=fp_src.is_ccw))
                for sa, sb in surviving[1:-1]:
                    sub_fps.append(fp_src.extract_subpath(sa, sb))
            else:
                for sa, sb in surviving:
                    sub_fps.append(fp_src.extract_subpath(sa, sb))

            for sub_fp in sub_fps:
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
        is_convex_quad = False
        quad_ccw = True
        if n_prof == 4:
            crosses: list[float] = []
            for k in range(4):
                p0 = prof[k]
                p1 = prof[(k + 1) % 4]
                p2 = prof[(k + 2) % 4]
                crosses.append(
                    (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0])
                )
            if all(c > 1e-11 for c in crosses):
                is_convex_quad = True
                quad_ccw = True
            elif all(c < -1e-11 for c in crosses):
                is_convex_quad = True
                quad_ccw = False
        if is_convex_quad:
            idx_end = (0, 1, 2, 3) if quad_ccw else (0, 3, 2, 1)
            idx_start = (0, 3, 2, 1) if quad_ccw else (0, 1, 2, 3)
            fs = bm.faces.new(tuple(rings[0][idx] for idx in idx_start))
            fs.material_index = mat_idx
            fe = bm.faces.new(tuple(rings[-1][idx] for idx in idx_end))
            fe.material_index = mat_idx
            px_min = min(p[0] for p in prof)
            py_min = min(p[1] for p in prof)
            px_span = max(1e-5, max(p[0] for p in prof) - px_min)
            py_span = max(1e-5, max(p[1] for p in prof) - py_min)
            for lp, idx in zip(fs.loops, idx_start):
                lp[uv_layer].uv = (
                    0.002 + 0.996 * (prof[idx][0] - px_min) / px_span,
                    0.002 + 0.996 * (prof[idx][1] - py_min) / py_span,
                )
            for lp, idx in zip(fe.loops, idx_end):
                lp[uv_layer].uv = (
                    0.002 + 0.996 * (prof[idx][0] - px_min) / px_span,
                    0.002 + 0.996 * (prof[idx][1] - py_min) / py_span,
                )
            created_faces.extend((fs, fe))
        elif n_prof == 6:
            # Clean 2-interior-vertex zero-T-junction end-cap for convex 6-vert coping, plinth & baseboard profiles
            # (2 quads + 4 balanced tris, ZERO perimeter splits, ZERO ear-clip slivers!)
            px_min = min(p[0] for p in prof)
            px_max = max(p[0] for p in prof)
            py_min = min(p[1] for p in prof)
            py_max = max(p[1] for p in prof)
            px_span = max(1e-5, px_max - px_min)
            py_span = max(1e-5, py_max - py_min)
            area6 = sum(
                prof[k][0] * prof[(k + 1) % 6][1] - prof[(k + 1) % 6][0] * prof[k][1]
                for k in range(6)
            )
            ccw6 = area6 > 0.0

            def _plane_basis_from_ring(ring_v: list[bmesh.types.BMVert]):
                """Recover exact `(p0_2d, o3, du_vec, dv_vec)` mapping any 2D `(u, v)` onto the ring plane."""
                p0 = prof[0]
                best_det = 0.0
                best_ij = (1, 2)
                for ia in range(1, n_prof):
                    ax, ay = prof[ia][0] - p0[0], prof[ia][1] - p0[1]
                    for ib in range(ia + 1, n_prof):
                        bx, by = prof[ib][0] - p0[0], prof[ib][1] - p0[1]
                        det = abs(ax * by - ay * bx)
                        if det > best_det:
                            best_det = det
                            best_ij = (ia, ib)
                ia, ib = best_ij
                ax, ay = prof[ia][0] - p0[0], prof[ia][1] - p0[1]
                bx, by = prof[ib][0] - p0[0], prof[ib][1] - p0[1]
                det = ax * by - ay * bx
                if abs(det) < 1e-12:
                    return None
                inv_d = 1.0 / det
                ea = ring_v[ia].co - ring_v[0].co
                eb = ring_v[ib].co - ring_v[0].co
                du_vec = (by * ea - ay * eb) * inv_d
                dv_vec = (-bx * ea + ax * eb) * inv_d
                return p0, ring_v[0].co, du_vec, dv_vec

            def _is_tall_chamf_ord(pseq) -> bool:
                return (
                    py_span > px_span * 1.05
                    and abs(pseq[5][0] - pseq[0][0]) < 1e-4
                    and abs(pseq[3][0] - pseq[2][0]) < 1e-4
                    and abs(pseq[2][1] - pseq[1][1]) < 1e-4
                    and abs(pseq[5][1] - pseq[4][1]) < 1e-4
                )

            tall_order: list[int] | None = None
            if _is_tall_chamf_ord(prof):
                tall_order = [0, 1, 2, 3, 4, 5]
            elif _is_tall_chamf_ord(list(reversed(prof))):
                tall_order = [5, 4, 3, 2, 1, 0]

            is_wide_coping = (
                abs(prof[5][0] - prof[0][0]) > 0.30 * px_span
                and abs(prof[1][1] - prof[0][1]) > 0.10 * py_span
            )

            if tall_order is not None:
                p_ord = [prof[k] for k in tall_order]
                area_ord = sum(
                    p_ord[k][0] * p_ord[(k + 1) % 6][1] - p_ord[(k + 1) % 6][0] * p_ord[k][1]
                    for k in range(6)
                )
                ccw_ord = area_ord > 0.0
                u_mid = 0.5 * (px_min + px_max)
                ins_y = min(0.32 * py_span, max(0.012, 0.55 * px_span))
                z_lo_i = max(p_ord[0][1] + 0.004, py_min + ins_y)
                z_hi_i = min(p_ord[3][1] - 0.004, py_max - ins_y)
                if z_hi_i <= z_lo_i + 1e-4:
                    z_lo_i = py_min + 0.35 * py_span
                    z_hi_i = py_min + 0.65 * py_span

                def _cap6_tall(ring_v: list[bmesh.types.BMVert], flip_cap: bool) -> None:
                    basis = _plane_basis_from_ring(ring_v)
                    if basis is None:
                        return
                    p0, o3, du_v, dv_v = basis
                    rv = [ring_v[k] for k in tall_order]
                    c_bot = bm.verts.new(o3 + du_v * (u_mid - p0[0]) + dv_v * (z_lo_i - p0[1]))
                    c_top = bm.verts.new(o3 + du_v * (u_mid - p0[0]) + dv_v * (z_hi_i - p0[1]))
                    uv_pt: dict[bmesh.types.BMVert, tuple[float, float]] = {
                        rv[k]: (
                            0.002 + 0.996 * (p_ord[k][0] - px_min) / px_span,
                            0.002 + 0.996 * (p_ord[k][1] - py_min) / py_span,
                        )
                        for k in range(6)
                    }
                    uv_pt[c_bot] = (
                        0.002 + 0.996 * (u_mid - px_min) / px_span,
                        0.002 + 0.996 * (z_lo_i - py_min) / py_span,
                    )
                    uv_pt[c_top] = (
                        0.002 + 0.996 * (u_mid - px_min) / px_span,
                        0.002 + 0.996 * (z_hi_i - py_min) / py_span,
                    )
                    polys6 = [
                        (rv[0], rv[1], c_bot),
                        (rv[1], rv[2], c_bot),
                        (rv[0], c_bot, c_top, rv[5]),
                        (c_bot, rv[2], rv[3], c_top),
                        (c_top, rv[3], rv[4]),
                        (c_top, rv[4], rv[5]),
                    ]
                    for vs in polys6:
                        v_ord = tuple(reversed(vs)) if flip_cap else vs
                        fc = bm.faces.new(v_ord)
                        fc.material_index = mat_idx
                        for lp in fc.loops:
                            lp[uv_layer].uv = uv_pt[lp.vert]
                        created_faces.append(fc)

                _cap6_tall(rings[0], flip_cap=ccw_ord)
                _cap6_tall(rings[-1], flip_cap=not ccw_ord)
            elif is_wide_coping:
                ins_x = min(0.28 * px_span, max(0.015, 0.35 * py_span))
                u_l = px_min + ins_x
                u_r = px_max - ins_x
                v_mid = py_min + 0.54 * py_span

                def _cap6_wide(ring_v: list[bmesh.types.BMVert], flip_cap: bool) -> None:
                    basis = _plane_basis_from_ring(ring_v)
                    if basis is None:
                        return
                    p0, o3, du_v, dv_v = basis
                    c_l = bm.verts.new(o3 + du_v * (u_l - p0[0]) + dv_v * (v_mid - p0[1]))
                    c_r = bm.verts.new(o3 + du_v * (u_r - p0[0]) + dv_v * (v_mid - p0[1]))
                    uv_pt: dict[bmesh.types.BMVert, tuple[float, float]] = {
                        ring_v[k]: (
                            0.002 + 0.996 * (prof[k][0] - px_min) / px_span,
                            0.002 + 0.996 * (prof[k][1] - py_min) / py_span,
                        )
                        for k in range(6)
                    }
                    uv_pt[c_l] = (
                        0.002 + 0.996 * (u_l - px_min) / px_span,
                        0.002 + 0.996 * (v_mid - py_min) / py_span,
                    )
                    uv_pt[c_r] = (
                        0.002 + 0.996 * (u_r - px_min) / px_span,
                        0.002 + 0.996 * (v_mid - py_min) / py_span,
                    )
                    polys6 = [
                        (ring_v[5], ring_v[0], c_l, c_r),
                        (ring_v[0], ring_v[1], c_l),
                        (ring_v[1], ring_v[2], c_l),
                        (ring_v[2], ring_v[3], c_r, c_l),
                        (ring_v[3], ring_v[4], c_r),
                        (ring_v[4], ring_v[5], c_r),
                    ]
                    for vs in polys6:
                        v_ord = tuple(reversed(vs)) if flip_cap else vs
                        fc = bm.faces.new(v_ord)
                        fc.material_index = mat_idx
                        for lp in fc.loops:
                            lp[uv_layer].uv = uv_pt[lp.vert]
                        created_faces.append(fc)

                _cap6_wide(rings[0], flip_cap=ccw6)
                _cap6_wide(rings[-1], flip_cap=not ccw6)
            else:
                prof_vecs = [Vector((x, y, 0.0)) for x, y in prof]
                cap_tris = tessellate_polygon([prof_vecs])
                for i0, i1, i2 in cap_tris:
                    p0t, p1t, p2t = prof[i0], prof[i1], prof[i2]
                    area2 = (p1t[0] - p0t[0]) * (p2t[1] - p0t[1]) - (p1t[1] - p0t[1]) * (p2t[0] - p0t[0])
                    if abs(area2) < 1e-11:
                        continue
                    if area2 < 0.0:
                        i1, i2 = i2, i1
                    fs = bm.faces.new((rings[0][i0], rings[0][i2], rings[0][i1]))
                    fs.material_index = mat_idx
                    for lp, idx in zip(fs.loops, (i0, i2, i1)):
                        lp[uv_layer].uv = (
                            0.002 + 0.996 * (prof[idx][0] - px_min) / px_span,
                            0.002 + 0.996 * (prof[idx][1] - py_min) / py_span,
                        )
                    fe = bm.faces.new((rings[-1][i0], rings[-1][i1], rings[-1][i2]))
                    fe.material_index = mat_idx
                    for lp, idx in zip(fe.loops, (i0, i1, i2)):
                        lp[uv_layer].uv = (
                            0.002 + 0.996 * (prof[idx][0] - px_min) / px_span,
                            0.002 + 0.996 * (prof[idx][1] - py_min) / py_span,
                        )
                    created_faces.extend((fs, fe))
        else:
            px_min_g = min(p[0] for p in prof)
            py_min_g = min(p[1] for p in prof)
            px_span_g = max(1e-5, max(p[0] for p in prof) - px_min_g)
            py_span_g = max(1e-5, max(p[1] for p in prof) - py_min_g)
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
                for lp, idx in zip(fs.loops, (i0, i2, i1)):
                    lp[uv_layer].uv = (
                        0.002 + 0.996 * (prof[idx][0] - px_min_g) / px_span_g,
                        0.002 + 0.996 * (prof[idx][1] - py_min_g) / py_span_g,
                    )
                fe = bm.faces.new((rings[-1][i0], rings[-1][i1], rings[-1][i2]))
                fe.material_index = mat_idx
                for lp, idx in zip(fe.loops, (i0, i1, i2)):
                    lp[uv_layer].uv = (
                        0.002 + 0.996 * (prof[idx][0] - px_min_g) / px_span_g,
                        0.002 + 0.996 * (prof[idx][1] - py_min_g) / py_span_g,
                    )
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
    detail_tier: str | dict[str, Any] | None = None,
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
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    pole_segs = tier.resolve_segs("hero")
    tube_segs = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")
    bev_segs = tier.resolve_segs("bevel")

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
    bolt_segs = max(6, tube_segs // 2)
    for k in range(4):
        ang = k * (0.5 * math.pi) + 0.25 * math.pi
        bx, by = rb * 1.86 * math.cos(ang), rb * 1.86 * math.sin(ang)
        quadflow.add_cylinder(bm_fix, (bx, by, 0.016), (bx, by, 0.042), 0.022, 0.022, segs=bolt_segs, mat_idx=0)
        quadflow.add_cylinder(bm_fix, (bx, by, 0.040), (bx, by, 0.068), 0.015, 0.014, segs=6, mat_idx=0)

    # Multi-ring tapered mast pole (keeps clean quad density along shaft & prevents intra-mesh disparity) + top finial
    n_mast_rings = max(6, pole_segs // 2)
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
    mat_baffle: int | None = None,
    wall_builder: WallShellBuilder | None = None,
    register_exclusion: bool = True,
) -> dict[str, Any]:
    """Build ONE monolithic shared-vertex pure-quad flanged architectural louver vent into `bm`.

    Engineering guarantees:
      - Single unified 2-manifold pure-quad island: perimeter masonry sleeve + integrated mitered
        ext/int casing flanges + solid recessed dark acoustic/weather plenum backing plate + all
        rain-shedding pitched louver blades welded directly into the left & right jambs on shared
        vertices (`0` disconnected boxes, `0` blade-to-jamb gaps, `0` see-through wall tunnel!).
      - 100% opaque to both straight normal and pitch-angled front-to-back rays via the recessed
        plenum backing plate.
      - Automatically registers a trim exclusion zone on `wall_builder` when bound to `opening`.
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
    ft = min(max(0.026, float(frame_t)), w * 0.18, h * 0.20)
    flap = max(0.020, float(flange_overlap))
    # Unify masonry sleeve embed (`we`) with `flap` AND seat casings strictly outward from `±0.5*frame_d`
    # so there are ZERO 4-8 mm coplanar casing micro-strips (`134x` aspect ratio elimination!).
    we = flap
    frame_d = wt + 0.016
    cproj = max(0.022, 0.5 * (frame_d - wt) + 0.014)
    y_ext_wall = 0.5 * wt
    y_int_wall = -0.5 * wt
    y_ext_thr = 0.5 * frame_d
    y_int_thr = -0.5 * frame_d
    y_ext_cas_in = y_ext_thr
    y_int_cas_in = y_int_thr
    y_ext_cas = y_ext_wall + cproj
    y_int_cas = y_int_wall - cproj

    # Solid recessed acoustic/weather plenum backing plate behind blades (guarantees 0 see-through tunnel!)
    y_plenum_in = y_int_wall + max(0.012, min(0.022, wt * 0.12))
    plenum_t = max(0.014, min(0.024, wt * 0.12))
    y_plenum_out = y_plenum_in + plenum_t
    y_blade_front = y_ext_wall - max(0.036, min(0.052, wt * 0.18))
    avail_blade_d = max(0.016, y_blade_front - (y_plenum_out + 0.010))
    blade_d_target = min(0.080, avail_blade_d)

    n_blades = max(2, int(blade_count))
    clear_h = max(0.08, h - 2.0 * ft)
    pitch_z = clear_h / n_blades
    t_blade = min(0.012, max(0.004, pitch_z * 0.26))
    pitch_rad = math.radians(max(5.0, min(65.0, abs(float(blade_pitch_deg)))))
    tan_p = math.tan(pitch_rad)
    # Keep sheared front-jamb reveal angle >= 35 deg (`dz_drop <= 0.72 * reveal_depth`) -> ZERO acute 9-deg slivers!
    reveal_front_d = max(0.012, y_ext_cas_in - y_blade_front)
    max_dz_drop = max(0.002, min(pitch_z - t_blade - 0.008, 0.72 * reveal_front_d))
    dz_drop = min(blade_d_target * tan_p, max_dz_drop)
    blade_d = max(0.014, min(blade_d_target, dz_drop / max(tan_p, 1e-4)))
    y_blade_back = y_blade_front - blade_d
    if y_blade_back <= y_plenum_out + 0.006:
        y_blade_back = y_plenum_out + 0.006
        blade_d = max(0.010, y_blade_front - y_blade_back)
        dz_drop = min(blade_d * tan_p, max_dz_drop)

    m_baffle = int(mat_frame if mat_baffle is None else mat_baffle)

    xs = _dedupe_sorted_ticks([-hw - flap, -hw - we, -hw + ft, hw - ft, hw + we, hw + flap])
    ys = _dedupe_sorted_ticks([
        y_int_cas, y_int_thr, y_int_cas_in, y_plenum_in, y_plenum_out,
        y_blade_back, y_blade_front, y_ext_cas_in, y_ext_thr, y_ext_cas,
    ])

    blade_z_ranges: list[tuple[float, float]] = []
    zs_raw: list[float] = [-flap, -we, ft, h - ft, h + we, h + flap]
    for bi in range(n_blades):
        zc_back = ft + (bi + 0.5) * pitch_z + 0.5 * dz_drop
        zb0 = zc_back - 0.5 * t_blade
        zb1 = zc_back + 0.5 * t_blade
        blade_z_ranges.append((zb0, zb1))
        zs_raw.extend((zb0, zb1))
    zs = _dedupe_sorted_ticks(zs_raw)

    ix_clear_L = min(range(len(xs)), key=lambda i: abs(xs[i] - (-hw + ft)))
    ix_clear_R = min(range(len(xs)), key=lambda i: abs(xs[i] - (hw - ft)))
    iy_blade_front = min(range(len(ys)), key=lambda i: abs(ys[i] - y_blade_front))
    blade_z_v_idxs = {iz for iz, zv in enumerate(zs) if (ft + 1e-4) < zv < (h - ft - 1e-4)}

    nx, ny, nz = len(xs) - 1, len(ys) - 1, len(zs) - 1
    cell_mat: dict[tuple[int, int, int], int] = {}
    plenum_cells: set[tuple[int, int, int]] = set()
    for ix in range(nx):
        xc = 0.5 * (xs[ix] + xs[ix + 1])
        in_clear_x = (-hw + ft <= xc <= hw - ft)
        in_sleeve_x = (-hw - we <= xc <= hw + we)
        in_cas_x = (-hw - flap <= xc <= hw + flap)
        for iy in range(ny):
            yc = 0.5 * (ys[iy] + ys[iy + 1])
            in_sleeve_y = (y_int_thr <= yc <= y_ext_thr)
            in_cas_y = (y_ext_cas_in <= yc <= y_ext_cas) or (y_int_cas <= yc <= y_int_cas_in)
            in_plenum_y = (y_plenum_in <= yc <= y_plenum_out)
            in_blade_y = (y_blade_back <= yc <= y_blade_front)
            for iz in range(nz):
                zc = 0.5 * (zs[iz] + zs[iz + 1])
                in_clear_z = (ft <= zc <= h - ft)
                in_clear = in_clear_x and in_clear_z
                if not in_clear:
                    if (in_sleeve_x and in_sleeve_y and (-we <= zc <= h + we)) or (
                        in_cas_x and in_cas_y and (-flap <= zc <= h + flap)
                    ):
                        cell_mat[(ix, iy, iz)] = int(mat_frame)
                else:
                    if in_plenum_y:
                        cell_mat[(ix, iy, iz)] = int(mat_frame)
                        plenum_cells.add((ix, iy, iz))
                    elif in_blade_y and any(zb0 <= zc <= zb1 for zb0, zb1 in blade_z_ranges):
                        cell_mat[(ix, iy, iz)] = int(mat_blades)

    def _vent_vpos(ix: int, iy: int, iz: int, x: float, y: float, z: float) -> Vector:
        if iy == iy_blade_front and ix_clear_L <= ix <= ix_clear_R and iz in blade_z_v_idxs:
            z = z - dz_drop
        return xf @ Vector((x, y, z))

    def _vent_mat_map(ix: int, iy: int, iz: int, fdir: str, base_m: int) -> int:
        if base_m == int(mat_blades):
            return base_m
        if (ix, iy, iz) in plenum_cells and fdir == "+Y":
            return m_baffle
        # Darken recessed chamber side walls strictly between plenum and blade front
        yc = 0.5 * (ys[iy] + ys[iy + 1])
        if y_plenum_out <= yc <= y_blade_front:
            xc = 0.5 * (xs[ix] + xs[ix + 1])
            zc = 0.5 * (zs[iz] + zs[iz + 1])
            if (fdir == "+X" and xc < -hw + ft) or (fdir == "-X" and xc > hw - ft):
                if ft <= zc <= h - ft:
                    return m_baffle
            if (fdir == "+Z" and zc < ft) or (fdir == "-Z" and zc > h - ft):
                if -hw + ft <= xc <= hw - ft:
                    return m_baffle
        return base_m

    bm_loc = bmesh.new()
    _emit_cell_grid_bmesh(
        bm_loc,
        xs,
        ys,
        zs,
        cell_mat,
        vertex_pos=_vent_vpos,
        mat_map=_vent_mat_map,
        clean_coplanar_loops=True,
    )
    quadflow.ensure_all_islands_outward(bm_loc)

    _copy_bmesh_into(bm_loc, bm)
    xs_w = [v.co.x for v in bm_loc.verts]
    ys_w = [v.co.y for v in bm_loc.verts]
    zs_w = [v.co.z for v in bm_loc.verts]
    bm_loc.free()

    bbox_min = [min(xs_w), min(ys_w), min(zs_w)]
    bbox_max = [max(xs_w), max(ys_w), max(zs_w)]

    if opening is not None:
        opening.meta["casing_overlap"] = float(flap)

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
        "vent_backed": True,
        "monolithic_frame": True,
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
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    wall_builder: WallShellBuilder | None = None,
    register_exclusion: bool = True,
    asset_set: str = "architecture_trim",
) -> bpy.types.Object:
    """Create a standalone monolithic quad-clean louver vent object (`vf_arch_role='wall_vent'`, `vf_vent_backed=True`)."""
    bm = bmesh.new()
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_blades = mats.get("blades", mats.get("blade"))
        m_baffle = mats.get("baffle", mats.get("plenum", mats.get("backing")))
        m_list: list[bpy.types.Material] | None = []

        def _reg_mat(mat_obj: bpy.types.Material | None, fallback_idx: int = 0) -> int:
            if mat_obj is None:
                return fallback_idx
            for i_existing, ex in enumerate(m_list):
                if ex == mat_obj:
                    return i_existing
            m_list.append(mat_obj)
            return len(m_list) - 1

        if m_frame is not None:
            idx_frame = _reg_mat(m_frame, 0)
            idx_blades = _reg_mat(m_blades, 0)
            if m_baffle is not None:
                idx_baffle = _reg_mat(m_baffle, 0)
            else:
                idx_baffle = 0
        else:
            idx_frame = 0
            idx_blades = _reg_mat(m_blades, 0)
            if m_baffle is not None:
                idx_baffle = _reg_mat(m_baffle, 0)
            else:
                idx_baffle = 0
        if not m_list:
            m_list = None
    elif isinstance(mats, (list, tuple)):
        raw_mats = [m for m in mats if m is not None]
        m_list = []
        remap_seq: list[int] = []
        for mat_obj in raw_mats:
            found = next((i for i, ex in enumerate(m_list) if ex == mat_obj), None)
            if found is None:
                found = len(m_list)
                m_list.append(mat_obj)
            remap_seq.append(found)
        if not m_list:
            m_list = None
        idx_frame = remap_seq[0] if len(remap_seq) > 0 else 0
        idx_blades = remap_seq[1] if len(remap_seq) > 1 else 0
        idx_baffle = remap_seq[2] if len(remap_seq) > 2 else 0  # Fallback to 0 (mat_frame), NEVER blades
    elif mats is not None:
        m_list = [mats]
        idx_frame = idx_blades = idx_baffle = 0
    else:
        m_list = None
        idx_frame = idx_blades = idx_baffle = 0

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
        mat_frame=idx_frame,
        mat_blades=idx_blades,
        mat_baffle=idx_baffle,
        wall_builder=wall_builder,
        register_exclusion=register_exclusion,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=m_list,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        triangulate=False,
        triangulate_ngons_only=True,
    )
    # Clean non-overlapping UV unwrap & island pack on louvered vent (0% UV overlap!)
    if len(ob.data.polygons) > 0:
        uv_v = ob.data.uv_layers.get("UVMap") or ob.data.uv_layers.new(name="UVMap")
        ob.data.uv_layers.active = uv_v
        core.ensure_object_mode()
        for o_sel in bpy.context.view_layer.objects:
            o_sel.select_set(False)
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        try:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(35.0), island_margin=0.02, scale_to_bounds=False)
            bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.02)
            bpy.ops.object.mode_set(mode="OBJECT")
        finally:
            core.ensure_object_mode()
            ob.select_set(False)
        bm_vu = bmesh.new()
        bm_vu.from_mesh(ob.data)
        quadflow._clamp_then_nudge_uvs(bm_vu)
        bm_vu.to_mesh(ob.data)
        bm_vu.free()
        ob.data.update()
    ob["vf_arch_role"] = "wall_vent"
    ob["vf_vent_backed"] = True
    ob["vf_monolithic_frame"] = True
    ob["vf_detail_class"] = "secondary_prop"
    ob["vf_vent_blade_pitch_deg"] = float(blade_pitch_deg)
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

    # Trim coping run ends flush (`0.20 mm` kerf) against the vertical step flashing saddle
    # (`-flash_proj` on low side, `+0.016` on high side) -> ZERO BVH overlap & ZERO WallShell back-to-back!
    flash_proj = max(0.020, float(step_flash_proj))
    flash_high_embed = 0.016
    step_kerf = 0.0015  # 1.5 mm expansion joint (> 1.0 mm back-to-back eps, < 2.0 mm float tol, 0 BVH overlap!)

    def _step_trim_at(s_val: float, run_z: float, is_start: bool) -> float:
        for st in steps:
            ss = float(st["s"])
            if any(ca + 1e-4 < ss < cb - 1e-4 for ca, cb in cuts):
                continue
            matches = (
                abs(s_val - ss) < 1e-4
                or (wall_builder.footprint.closed and ss < 1e-4 and abs(s_val - total_l) < 1e-4)
                or (wall_builder.footprint.closed and abs(ss - total_l) < 1e-4 and s_val < 1e-4)
            )
            if matches:
                # Sample actual run tangent heading AWAY from the step so 90-deg corner steps trim
                # past the full cross-wall width of the vertical return flashing box (`wt + d_in + 3 mm`)!
                s_probe = min(total_l, s_val + 0.02) if is_start else max(0.0, s_val - 0.02)
                _, _, tang_run, _ = wall_builder._sample_pair_at_s(s_probe)
                dir_away = Vector((tang_run.x, tang_run.y)) if is_start else Vector((-tang_run.x, -tang_run.y))
                if dir_away.length > 1e-7:
                    dir_away.normalize()
                t_into = Vector((st["tangent"].x * st["high_dir"], st["tangent"].y * st["high_dir"]))
                if t_into.length > 1e-7:
                    t_into.normalize()
                y_bas = Vector((-t_into.y, t_into.x))
                nrm_st = Vector((st["normal_out"].x, st["normal_out"].y))
                n_s = 1.0 if (y_bas.x * nrm_st.x + y_bas.y * nrm_st.y) >= 0.0 else -1.0
                ya_f = n_s * (-wt - d_in - 0.003)
                yb_f = n_s * (d_out + 0.003)
                max_proj = 0.0
                for cx_f in (-flash_proj, flash_high_embed):
                    for cy_f in (ya_f, yb_f):
                        v_off = t_into * cx_f + y_bas * cy_f
                        pr = float(v_off.dot(dir_away))
                        if pr > max_proj:
                            max_proj = pr
                base_trim = flash_proj if abs(run_z - float(st["z_low"])) <= abs(run_z - float(st["z_high"])) else flash_high_embed
                return max(base_trim, max_proj) + step_kerf
        return 0.0

    seg_list: list[dict[str, Any]] = []
    for run in runs:
        run_z = float(run["z_top"])
        surviving = _subtract_intervals([(run["s_start"], run["s_end"])], cuts, min_len=0.02)
        for sa, sb in surviving:
            sa_eff, sb_eff = float(sa), float(sb)
            t_a = _step_trim_at(sa_eff, run_z, True)
            t_b = _step_trim_at(sb_eff, run_z, False)
            if t_a > 0.0 and (sb_eff - sa_eff) > (t_a + t_b + 0.02):
                sa_eff += t_a
            if t_b > 0.0 and (sb_eff - sa_eff) > (t_b + 0.02):
                sb_eff -= t_b
            if sb_eff - sa_eff > 0.015:
                seg_list.append({"sa": sa_eff, "sb": sb_eff, "z_top": run_z})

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
        auto_uv=False,
        pack_existing_uvs=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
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
    margin: float | None = None,
    casing_overlap: float = 0.024,
    embed_into_casing: float = 0.008,
    asset_set: str = "architecture_trim",
) -> bpy.types.Object:
    """Create a flush-grounded base plinth object anchored strictly at `min_z == ground_z - embed_below`.

    Never floats above ground/sidewalk (square vertical base with top water-table bevel only),
    automatically segments & tucks cleanly behind door casings (`0.0 mm` raw wall sliver!) with
    closed-loop `s=0` corner miters, and tags `vf_arch_role='plinth'` + `vf_ground_z`.
    """
    bm = bmesh.new()
    gz = float(ground_z)
    eb = max(0.0, float(embed_below))
    h_eff = max(0.05, float(height)) + eb
    z_start = gz - eb
    proj = max(0.012, float(projection))
    bev = min(max(0.004, float(top_bevel)), h_eff * 0.25, proj * 0.5)
    ew = max(0.005, float(embed_wall))
    bot_chamf = min(ew + 0.003, h_eff * 0.25)
    plinth_prof = [
        (-ew, bot_chamf),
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
            casing_overlap=casing_overlap,
            embed_into_casing=embed_into_casing,
        )
    else:
        eff_margin = (
            float(margin)
            if margin is not None
            else max(0.0, float(casing_overlap) - max(0.0, float(embed_into_casing)))
        )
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
            clearance_margin=eff_margin,
        )

    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=[mat] if mat is not None else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=False,
        pack_existing_uvs=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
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
    detail_tier: str | dict[str, Any] | None = None,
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
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    cyl_segs = tier.resolve_segs("hero")
    # Round ring segments to multiple of 4 (never exceeding cyl_segs) for exact bay deck welding
    ring_segs = max(8, (cyl_segs // 4) * 4)
    minor_segs = min(cyl_segs, max(6, int(tier.tube_segs) // 2))
    b_segs = tier.resolve_segs("bevel")
    is_low = cyl_segs <= 8
    is_std = cyl_segs <= 16
    guard_major = min(cyl_segs, 8 if is_low else (12 if is_std else min(20, cyl_segs)))
    guard_minor = 5 if (is_low or is_std) else 6
    motor_segs = min(cyl_segs, 8 if is_low else min(20, cyl_segs))
    detail_b_segs = 1 if (is_low or is_std) else b_segs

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
            0.012, curb_h - 0.008, mat_idx=mat_dark, bevel=0.002, bevel_segments=b_segs,
        )

    # 2. Lower solid condenser cabinet body (z = curb_h - 0.004 .. h_well_floor) with beveled panel-seam quad grid
    #    so cabinet island density stays well-balanced with fan shrouds & hubs (`intra_mesh_spread < 10x` across all tiers!)
    cab_z0 = curb_h - 0.004
    cab_h = max(0.08, h_well_floor - cab_z0)
    cab_segs = (4, 3, 2) if is_low else ((6, 4, 3) if is_std else (10, 7, 5))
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
            bevel_segments=detail_b_segs,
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
                bevel=0.0015,
                bevel_segments=detail_b_segs,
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
                bevel=0.002, bevel_segments=detail_b_segs,
            )
        for li in range(n_louvers):
            lz = louver_z0 + ((li + 0.5) / n_louvers) * (louver_z1 - louver_z0)
            quadflow.add_box(
                bm_loc,
                (0.0, y_wall + sy * 0.014, lz),
                (louver_span_x - 0.020, 0.024, 0.010),
                mat_idx=mat_dark,
                rot_euler=(sy * math.radians(28.0), 0.0, 0.0),
                bevel=0.0015,
                bevel_segments=detail_b_segs,
            )

    # Service access panel + electrical disconnect box on -X end wall (inset 2% W from panel +Y edge -> 0 coplanar ZF!)
    quadflow.add_box_bounds(
        bm_loc, -0.5 * L - 0.012, -0.5 * L + 0.006, -0.34 * W, 0.34 * W,
        curb_h + 0.07, h_well_floor - 0.06, mat_idx=mat_cabinet,
        bevel=0.004, bevel_segments=b_segs,
    )
    quadflow.add_box_bounds(
        bm_loc, -0.5 * L - 0.095, -0.5 * L + 0.004, 0.14 * W, 0.32 * W,
        curb_h + 0.22, curb_h + 0.48, mat_idx=mat_dark,
        bevel=0.004, bevel_segments=b_segs,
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
    detail_tier: str | dict[str, Any] | None = None,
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
# Universal Gap-Free Window & Curtain Wall Assemblies (Straight & Curved)
# ---------------------------------------------------------------------------

def _window_opening_frame(opening: OpeningRecord) -> tuple[Vector, Vector, Vector, float]:
    """Return right-handed `(x_dir, y_out, z_up, yaw_rad)` aligned to `opening`."""
    y_out = Vector((float(opening.normal_out.x), float(opening.normal_out.y), 0.0))
    y_out = y_out.normalized() if y_out.length > 1e-9 else Vector((0.0, 1.0, 0.0))
    z_up = Vector((0.0, 0.0, 1.0))
    x_dir = y_out.cross(z_up).normalized()
    yaw = math.atan2(x_dir.y, x_dir.x)
    return x_dir, y_out, z_up, yaw


def _copy_bmesh_into(src_bm: bmesh.types.BMesh, dst_bm: bmesh.types.BMesh) -> list[bmesh.types.BMVert]:
    """Copy all vertices, faces, material indices, and `UVMap` loops from `src_bm` into `dst_bm`."""
    vmap = {v: dst_bm.verts.new(v.co) for v in src_bm.verts}
    dst_uv = dst_bm.loops.layers.uv.get("UVMap") or dst_bm.loops.layers.uv.new("UVMap")
    src_uv = src_bm.loops.layers.uv.get("UVMap")
    for f in src_bm.faces:
        nf = dst_bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        if src_uv is not None:
            for slp, dlp in zip(f.loops, nf.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()
    return list(vmap.values())


def tag_window_metadata(ob: bpy.types.Object, info: dict[str, Any]) -> bpy.types.Object:
    """Apply standard `vf_window_*` and `vf_opening_*` QA metadata onto a window/curtain-wall object."""
    ob["vf_window_id"] = str(info["window_id"])
    ob["vf_window_role"] = str(info["window_role"])
    ob["vf_opening_id"] = str(info["opening_id"])
    ob["vf_opening_center"] = list(info["opening_center"])
    ob["vf_opening_u_axis"] = list(info["opening_u_axis"])
    ob["vf_opening_normal"] = list(info["opening_normal"])
    ob["vf_opening_width"] = float(info["opening_width"])
    ob["vf_opening_height"] = float(info["opening_height"])
    ob["vf_wall_thickness"] = float(info["wall_thickness"])
    ob["vf_monolithic_frame"] = bool(info.get("monolithic_frame", True))
    if info.get("arc_pts"):
        ob["vf_window_arc_pts"] = json.dumps(info["arc_pts"])
    ob["vf_detail_class"] = "glazing"
    ob["vf_arch_role"] = str(info["window_role"])
    return ob


def _split_bmesh_by_material_index(
    bm: bmesh.types.BMesh,
    extract_mat_idx: int,
) -> bmesh.types.BMesh:
    """Extract all faces with `material_index == extract_mat_idx` from `bm` into a new BMesh.

    Removes extracted faces (and any now-orphaned edges/verts) from `bm` in place and remaps
    extracted faces to `material_index = 0` in the returned BMesh, preserving `UVMap`.
    """
    bm_out = bmesh.new()
    src_uv = bm.loops.layers.uv.get("UVMap")
    dst_uv = bm_out.loops.layers.uv.new("UVMap") if src_uv is not None else None

    target_faces = [f for f in bm.faces if f.material_index == int(extract_mat_idx)]
    if not target_faces:
        return bm_out

    vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
    for f in target_faces:
        nverts = []
        for v in f.verts:
            nv = vmap.get(v)
            if nv is None:
                nv = bm_out.verts.new(v.co)
                vmap[v] = nv
            nverts.append(nv)
        nf = bm_out.faces.new(nverts)
        nf.material_index = 0
        if src_uv is not None and dst_uv is not None:
            for slp, dlp in zip(f.loops, nf.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()

    bmesh.ops.delete(bm, geom=target_faces, context="FACES")
    orphan_edges = [e for e in bm.edges if not e.link_faces]
    if orphan_edges:
        bmesh.ops.delete(bm, geom=orphan_edges, context="EDGES")
    orphan_verts = [v for v in bm.verts if not v.link_faces]
    if orphan_verts:
        bmesh.ops.delete(bm, geom=orphan_verts, context="VERTS")
    return bm_out


def _create_separate_glass_object(
    bm_glass: bmesh.types.BMesh,
    parent_ob: bpy.types.Object,
    col: bpy.types.Collection,
    *,
    glass_mat: bpy.types.Material | None = None,
    glass_name: str | None = None,
    window_role: str = "glass",
    arch_role: str = "glass",
    parent_tag: str = "vf_parent_window",
    asset_set: str = "glazing",
    sharp_angle: float = 32.0,
) -> bpy.types.Object | None:
    """Finalize extracted glass geometry into a standalone `*_Glass` Mesh object tagged for Blender/GLB/Roblox."""
    if len(bm_glass.faces) == 0:
        bm_glass.free()
        return None
    g_name = str(glass_name or f"{parent_ob.name}_Glass")
    quadflow.ensure_all_islands_outward(bm_glass)
    glass_ob = quadflow.finalize_part(
        bm_glass,
        g_name,
        col,
        mats=[glass_mat] if glass_mat is not None else None,
        smooth=False,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    glass_ob.location = parent_ob.location.copy()
    glass_ob.rotation_euler = parent_ob.rotation_euler.copy()
    glass_ob.scale = parent_ob.scale.copy()
    glass_ob["sc_part"] = g_name
    glass_ob["sc_role"] = "glass"
    glass_ob["vf_window_role"] = str(window_role)
    glass_ob["vf_arch_role"] = str(arch_role)
    glass_ob[str(parent_tag)] = parent_ob.name
    glass_ob["vf_detail_class"] = "glazing"
    glass_ob["vf_asset_set"] = str(asset_set)
    if parent_ob.get("vf_opening_id"):
        glass_ob["vf_opening_id"] = str(parent_ob["vf_opening_id"])
    parent_ob["vf_glass_object"] = g_name
    return glass_ob


def split_glass_from_object(
    ob: bpy.types.Object,
    col: bpy.types.Collection,
    *,
    glass_materials: Sequence[str | bpy.types.Material] | None = None,
    glass_suffix: str = "_Glass",
    parent_tag: str = "vf_parent_window",
    window_role: str = "glass",
    arch_role: str = "glass",
    asset_set: str = "glazing",
    movable: bool | None = None,
) -> bpy.types.Object | None:
    """Split all glass-material faces out of `ob` into a separate `<ob.name>_Glass` mesh object.

    Leaves `ob` with ZERO glass faces and removes unused glass material slots from `ob.data`,
    so both Blender and Roblox Studio get separate opaque frame and transparent `Material=Glass` objects.
    """
    if ob is None or ob.type != "MESH" or ob.data is None:
        return None
    me = ob.data
    if not me.materials or len(me.polygons) == 0:
        return None

    explicit_names: set[str] = set()
    explicit_mats: set[bpy.types.Material] = set()
    for gm in (glass_materials or ()):
        if isinstance(gm, str):
            explicit_names.add(gm.lower())
        elif gm is not None:
            explicit_mats.add(gm)
            explicit_names.add(gm.name.lower())

    def _is_glass_slot(mat: bpy.types.Material | None) -> bool:
        if mat is None:
            return False
        if explicit_mats or explicit_names:
            return (mat in explicit_mats) or (mat.name.lower() in explicit_names)
        if str(mat.get("sc_role") or "").strip().lower() == "glass":
            return True
        low = mat.name.lower()
        return ("glass" in low) or ("glazing" in low) or ("window_pane" in low)

    glass_slot_indices = [i for i, m in enumerate(me.materials) if _is_glass_slot(m)]
    if not glass_slot_indices:
        return None
    glass_slot_set = set(glass_slot_indices)
    primary_glass_mat = me.materials[glass_slot_indices[0]]

    bm = bmesh.new()
    bm.from_mesh(me)
    target_faces = [f for f in bm.faces if f.material_index in glass_slot_set]
    if not target_faces:
        bm.free()
        return None
    if len(target_faces) == len(bm.faces):
        bm.free()
        return None

    bm_glass = bmesh.new()
    src_uv = bm.loops.layers.uv.get("UVMap")
    dst_uv = bm_glass.loops.layers.uv.new("UVMap") if src_uv is not None else None
    vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
    for f in target_faces:
        nverts = []
        for v in f.verts:
            nv = vmap.get(v)
            if nv is None:
                nv = bm_glass.verts.new(v.co)
                vmap[v] = nv
            nverts.append(nv)
        nf = bm_glass.faces.new(nverts)
        nf.material_index = 0
        if src_uv is not None and dst_uv is not None:
            for slp, dlp in zip(f.loops, nf.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()

    bmesh.ops.delete(bm, geom=target_faces, context="FACES")
    orphan_edges = [e for e in bm.edges if not e.link_faces]
    if orphan_edges:
        bmesh.ops.delete(bm, geom=orphan_edges, context="EDGES")
    orphan_verts = [v for v in bm.verts if not v.link_faces]
    if orphan_verts:
        bmesh.ops.delete(bm, geom=orphan_verts, context="VERTS")

    # Compact remaining non-glass material slots on `ob.data`
    # Note: `me.materials.clear()` resets polygon material_index to 0 in Blender,
    # so update `me.materials` BEFORE writing `bm.to_mesh(me)`.
    old_mats = list(me.materials)
    keep_old_indices = [i for i in range(len(old_mats)) if i not in glass_slot_set]
    remap = {old_i: new_i for new_i, old_i in enumerate(keep_old_indices)}
    for f in bm.faces:
        f.material_index = remap.get(f.material_index, 0)

    me.materials.clear()
    for oi in keep_old_indices:
        me.materials.append(old_mats[oi])
    bm.to_mesh(me)
    bm.free()
    me.update()

    glass_ob = _create_separate_glass_object(
        bm_glass,
        ob,
        col,
        glass_mat=primary_glass_mat,
        glass_name=f"{ob.name}{glass_suffix}",
        window_role=window_role,
        arch_role=arch_role,
        parent_tag=parent_tag,
        asset_set=asset_set,
    )
    if glass_ob is not None and movable is not None:
        glass_ob["vf_movable"] = bool(movable)
    return glass_ob


def collect_glass_objects(objs: Sequence[bpy.types.Object | None]) -> list[bpy.types.Object]:
    """Return `objs` plus any separate `*_Glass` sibling objects referenced by `vf_glass_object` (deduped)."""
    out: list[bpy.types.Object] = []
    seen: set[int] = set()
    for ob in (objs or ()):
        if ob is None:
            continue
        ptr = ob.as_pointer()
        if ptr not in seen:
            seen.add(ptr)
            out.append(ob)
        g_name = str(ob.get("vf_glass_object") or "").strip()
        if g_name:
            g_ob = bpy.data.objects.get(g_name)
            if g_ob is not None and g_ob.as_pointer() not in seen:
                seen.add(g_ob.as_pointer())
                out.append(g_ob)
    return out


def add_window_assembly_bmesh(
    bm: bmesh.types.BMesh,
    opening: OpeningRecord,
    *,
    frame_t: float = 0.052,
    frame_d: float | None = None,
    wall_embed: float = 0.020,
    emit_casing: bool = True,
    casing_overlap: float = 0.022,
    casing_proj: float = 0.018,
    emit_sill_casing: bool = True,
    mullion_cols: int = 1,
    mullion_rows: int = 1,
    mullion_w: float = 0.044,
    mullion_d: float | None = None,
    glass_t: float = 0.014,
    glass_embed: float = 0.012,
    bevel: float = 0.002,
    mat_frame: int = 0,
    mat_glass: int = 1,
    name: str | None = None,
) -> dict[str, Any]:
    """Build a gap-free monolithic pure-quad rectangular window assembly from an `OpeningRecord`.

    Engineering guarantees:
      - Entire perimeter jambs + sill + head + integrated ext/int casing flanges + ALL vertical
        mullions & horizontal transoms are built as ONE single pure-quad 2-manifold monolithic
        frame island via `_emit_cell_grid_bmesh` (`0` stacked corner boxes, `0` casing overlap
        ledges, `0` bevel corner notches, `0` diagonal mullion shading twist!).
      - All 4 perimeter receptor members embed `>= 20 mm` solidly into masonry (`wall_embed`),
        and ext/int aluminum casing flanges overlap masonry by `>= 22 mm`.
      - Glass pane embeds `>= 12 mm` inside every surrounding jamb, sill, and head.
    """
    if not isinstance(opening, OpeningRecord):
        raise TypeError("add_window_assembly_bmesh requires a real OpeningRecord from WallShellBuilder.")

    _x_dir, _y_out, _z_up, yaw = _window_opening_frame(opening)
    xf = Matrix.Translation(opening.origin_sill.copy()) @ Matrix.Rotation(yaw, 4, "Z")

    w = float(opening.width)
    h = float(opening.height)
    wt = float(opening.wall_t)
    hw = 0.5 * w

    ft = min(max(0.028, float(frame_t)), w * 0.22, h * 0.22)
    fd = max(wt + 0.014, float(frame_d) if frame_d is not None else (wt + 0.020))
    clap = max(0.024, float(casing_overlap), float(wall_embed))
    # Unify masonry receptor embed (`we`) with `casing_overlap` when casing is enabled AND seat casing
    # strictly outward from `±0.5*fd`: eliminates 4 mm coplanar casing-vs-receptor strips that exploded
    # `subdivide_elongated_coplanar_quads` to 20k+ tris while preserving full >= 24 mm masonry seating!
    we = clap if emit_casing else max(0.020, float(wall_embed))
    cproj = max(float(casing_proj), 0.5 * (fd - wt) + 0.014)
    md = min(wt * 0.72, fd - 0.024) if mullion_d is None else max(0.028, min(float(mullion_d), fd - 0.014))
    g_emb = max(0.012, min(float(glass_embed), ft - 0.008))
    gt = max(0.006, min(float(glass_t), md - 0.008))

    ncols = max(1, int(mullion_cols))
    nrows = max(1, int(mullion_rows))
    clear_w = max(0.05, w - 2.0 * ft)
    clear_h = max(0.05, h - 2.0 * ft)
    mw = min(max(0.022, float(mullion_w)), clear_w / max(2, ncols) * 0.35)
    mh = min(max(0.022, float(mullion_w)), clear_h / max(2, nrows) * 0.35)

    mullion_x_ranges: list[tuple[float, float]] = []
    for ci in range(1, ncols):
        mx = -0.5 * clear_w + (ci / ncols) * clear_w
        mullion_x_ranges.append((mx - 0.5 * mw, mx + 0.5 * mw))

    transom_z_ranges: list[tuple[float, float]] = []
    for ri in range(1, nrows):
        mz = ft + (ri / nrows) * clear_h
        transom_z_ranges.append((mz - 0.5 * mh, mz + 0.5 * mh))

    xs_raw: list[float] = [-hw - we, -hw + ft, hw - ft, hw + we]
    if emit_casing:
        xs_raw.extend((-hw - clap, hw + clap))
    for xa, xb in mullion_x_ranges:
        xs_raw.extend((xa, xb))
    xs = _dedupe_sorted_ticks(xs_raw)

    y_cas_in = 0.5 * fd
    ys_raw: list[float] = [-0.5 * fd, 0.5 * fd]
    if emit_casing:
        ys_raw.extend((-0.5 * wt - cproj, 0.5 * wt + cproj))
    if mullion_x_ranges or transom_z_ranges:
        ys_raw.extend((-0.5 * md, 0.5 * md))
    ys = _dedupe_sorted_ticks(ys_raw)

    zs_raw: list[float] = [-we, ft, h - ft, h + we]
    if emit_casing:
        zs_raw.append(h + clap)
        zs_raw.append(-clap if emit_sill_casing else 0.0)
    for za, zb in transom_z_ranges:
        zs_raw.extend((za, zb))
    zs = _dedupe_sorted_ticks(zs_raw)

    nx, ny, nz = len(xs) - 1, len(ys) - 1, len(zs) - 1
    cz_bot = -clap if emit_sill_casing else 0.0
    y_fd_half = 0.5 * fd
    y_md_half = 0.5 * md
    y_cas_half = 0.5 * wt + cproj

    cell_mat: dict[tuple[int, int, int], int] = {}
    for ix in range(nx):
        xc = 0.5 * (xs[ix] + xs[ix + 1])
        in_daylight_x = (-hw + ft <= xc <= hw - ft)
        in_rec_x = (-hw - we <= xc <= hw + we)
        in_cas_x = (-hw - clap <= xc <= hw + clap)
        in_mul_x = any(xa <= xc <= xb for xa, xb in mullion_x_ranges)
        for iy in range(ny):
            yc = 0.5 * (ys[iy] + ys[iy + 1])
            in_rec_y = (-y_fd_half <= yc <= y_fd_half)
            in_cas_y = emit_casing and (
                (y_cas_in <= yc <= y_cas_half) or (-y_cas_half <= yc <= -y_cas_in)
            )
            in_mul_y = (-y_md_half <= yc <= y_md_half)
            for iz in range(nz):
                zc = 0.5 * (zs[iz] + zs[iz + 1])
                in_daylight_z = (ft <= zc <= h - ft)
                in_daylight = in_daylight_x and in_daylight_z
                solid = False
                # 1. Perimeter masonry receptor frame (jambs, sill, head)
                if in_rec_x and in_rec_y and (-we <= zc <= h + we) and not in_daylight:
                    solid = True
                # 2. Integrated exterior & interior casing flanges
                elif in_cas_x and in_cas_y and (cz_bot <= zc <= h + clap):
                    if emit_sill_casing:
                        if not in_daylight:
                            solid = True
                    else:
                        if (not in_daylight_x) or (zc >= h - ft):
                            solid = True
                # 3. Welded vertical mullions & horizontal transoms
                elif in_daylight and in_mul_y:
                    if in_mul_x or any(za <= zc <= zb for za, zb in transom_z_ranges):
                        solid = True
                if solid:
                    cell_mat[(ix, iy, iz)] = int(mat_frame)

    bm_loc = bmesh.new()
    _emit_cell_grid_bmesh(bm_loc, xs, ys, zs, cell_mat, clean_coplanar_loops=True)

    # Strictly contained glazing pane (`>= 12 mm` inside jambs, sill, and head -> ZERO exposed edge!)
    quadflow.add_box_bounds(
        bm_loc,
        -(0.5 * clear_w + g_emb), 0.5 * clear_w + g_emb,
        -0.5 * gt, 0.5 * gt,
        ft - g_emb, h - ft + g_emb,
        mat_idx=mat_glass, bevel=0.0,
    )

    bmesh.ops.transform(bm_loc, matrix=xf, verts=list(bm_loc.verts))
    quadflow.ensure_all_islands_outward(bm_loc)
    _copy_bmesh_into(bm_loc, bm)
    bm_loc.free()

    opening.meta["casing_overlap"] = float(clap) if emit_casing else 0.0

    return {
        "window_id": str(name or opening.name),
        "window_role": "window",
        "monolithic_frame": True,
        "opening_id": str(opening.name),
        "opening_center": [round(float(c), 5) for c in opening.center],
        "opening_u_axis": [round(float(c), 5) for c in opening.u_axis],
        "opening_normal": [round(float(c), 5) for c in opening.normal_out],
        "opening_width": float(w),
        "opening_height": float(h),
        "wall_thickness": float(wt),
        "wall_embed": float(we),
        "glass_embed": float(g_emb),
        "arc_pts": None,
    }


def add_window_assembly(
    col: bpy.types.Collection,
    opening: OpeningRecord,
    name: str,
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    asset_set: str = "architecture_glazing",
    sharp_angle: float = 32.0,
    separate_glass: bool = True,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a standalone, quad-clean, QA-tagged gap-free window assembly object (`vf_window_role='window'`).

    When `separate_glass=True` (default), extracts the glazing pane into a separate `<name>_Glass`
    Mesh object (`sc_role='glass'`, `vf_window_role='glass'`, `vf_parent_window=name`) linked into
    `col` so the frame stays 100% opaque and glass stays cleanly transparent in Blender, GLB & Roblox Studio.
    """
    m_frame = None
    m_glass = None
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_glass = mats.get("glass")
        mat_list = [m for m in (m_frame, m_glass) if m is not None] or None
        idx_f, idx_g = 0, (1 if (m_frame is not None and m_glass is not None) else 0)
    elif isinstance(mats, (list, tuple)):
        mat_list = [m for m in mats if m is not None] or None
        m_frame = mat_list[0] if mat_list else None
        m_glass = mat_list[1] if (mat_list and len(mat_list) > 1) else None
        idx_f, idx_g = 0, (1 if (mat_list and len(mat_list) > 1) else 0)
    elif mats is not None:
        m_frame = mats
        mat_list = [mats]
        idx_f = idx_g = 0
    else:
        mat_list = None
        idx_f = idx_g = 0

    bm = bmesh.new()
    info = add_window_assembly_bmesh(
        bm,
        opening,
        mat_frame=0 if separate_glass else idx_f,
        mat_glass=1 if separate_glass else idx_g,
        name=name,
        **kwargs,
    )
    bm_glass = _split_bmesh_by_material_index(bm, 1) if separate_glass else None
    frame_mats = ([m_frame] if m_frame is not None else None) if separate_glass else mat_list
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=frame_mats,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
    )
    tag_window_metadata(ob, info)
    if bm_glass is not None:
        _create_separate_glass_object(
            bm_glass,
            ob,
            col,
            glass_mat=m_glass,
            glass_name=f"{name}_Glass",
            window_role="glass",
            arch_role="glass",
            parent_tag="vf_parent_window",
            asset_set="glazing",
            sharp_angle=float(sharp_angle),
        )
    return ob


def add_portal_frame_bmesh(
    bm: bmesh.types.BMesh,
    opening: OpeningRecord,
    *,
    jamb_w: float = 0.048,
    head_h: float = 0.052,
    frame_d: float | None = None,
    wall_embed: float = 0.020,
    sill_embed: float = 0.006,
    emit_casing: bool = True,
    casing_overlap: float = 0.048,
    casing_head_overlap: float | None = None,
    casing_proj: float = 0.022,
    interior_wall_inset: float = 0.0,
    emit_interior_casing: bool = True,
    emit_threshold: bool = False,
    threshold_h: float = 0.004,
    threshold_embed: float = 0.014,
    threshold_inset: float = 0.014,
    mat_frame: int = 0,
    mat_threshold: int = 1,
    name: str | None = None,
) -> dict[str, Any]:
    """Build ONE monolithic pure-quad 2-manifold portal frame (jambs, head, optional casing & threshold)
    strictly bound to `OpeningRecord` via `_emit_cell_grid_bmesh`.

    Engineering guarantees:
      - Single welded pure-quad island (`0` stacked boxes, `0` bevel corner notches).
      - Jambs extend cleanly down to `z = -sill_embed` (never floating above slab) and embed
        `>= wall_embed` into masonry sides and lintel.
      - When `interior_wall_inset > 0`, stops cleanly inside the interior wall face
        (`y_int = -0.5 * wall_t + interior_wall_inset`) to clear interior sectional track zones.
      - Publishes `opening.meta["casing_overlap"]` so `add_plinth(..., margin=None)` automatically
        tucks plinths 8 mm behind exterior portal casings.
    """
    if not isinstance(opening, OpeningRecord):
        raise TypeError("add_portal_frame_bmesh requires a real OpeningRecord from WallShellBuilder.")

    _x_dir, _y_out, _z_up, yaw = _window_opening_frame(opening)
    xf = Matrix.Translation(opening.origin_sill.copy()) @ Matrix.Rotation(yaw, 4, "Z")

    w = float(opening.width)
    h = float(opening.height)
    wt = float(opening.wall_t)
    hw = 0.5 * w

    jw = min(max(0.020, float(jamb_w)), w * 0.25)
    hh = min(max(0.020, float(head_h)), h * 0.25)
    se = max(0.0, float(sill_embed))

    wall_d = max(wt + 0.014, float(frame_d) if frame_d is not None else (wt + 0.020))
    y_ext = 0.5 * wall_d
    inset_int = max(0.0, float(interior_wall_inset))
    y_int = (-0.5 * wt + inset_int) if inset_int > 1e-6 else (-0.5 * wall_d)
    y_int = min(y_ext - 0.030, y_int)

    clap_j = max(0.024, float(casing_overlap), float(wall_embed)) if emit_casing else 0.0
    clap_h = (
        max(0.024, float(casing_head_overlap) if casing_head_overlap is not None else clap_j, float(wall_embed))
        if emit_casing
        else 0.0
    )
    # Unify masonry receptor embed (`we`) with `clap_j`/`clap_h` when casing is enabled AND seat casing
    # strictly outward from `y_ext`/`y_int` -> eliminates 4 mm coplanar casing strips (`685x` AR fix!).
    we_x = clap_j if emit_casing else max(0.0, float(wall_embed))
    we_z = clap_h if emit_casing else max(0.0, float(wall_embed))
    we = we_x
    cproj = max(float(casing_proj), (y_ext - 0.5 * wt) + 0.014, 0.016)
    y_ext_cas_in = y_ext
    y_ext_cas = 0.5 * wt + cproj

    use_int_cas = bool(emit_casing and emit_interior_casing and inset_int <= 1e-6)
    y_int_cas_in = y_int
    y_int_cas = -0.5 * wt - cproj

    thr_h = max(0.001, float(threshold_h))
    thr_bot = min(-se, -max(0.0, float(threshold_embed)))
    t_inset = max(0.0, float(threshold_inset))
    y_thr_0 = min(y_int + t_inset, 0.5 * (y_int + y_ext) - 0.010)
    y_thr_1 = max(y_ext - t_inset, 0.5 * (y_int + y_ext) + 0.010)
    if t_inset > 1e-5:
        y_thr_0 = max(y_int + 0.012, y_thr_0)
        y_thr_1 = min(y_ext - 0.012, y_thr_1)

    xs_raw: list[float] = [-hw - we_x, -hw + jw, hw - jw, hw + we_x]
    if emit_casing and clap_j > 1e-5:
        xs_raw.extend((-hw - clap_j, hw + clap_j))
    xs = _dedupe_sorted_ticks(xs_raw)

    ys_raw: list[float] = [y_int, y_ext]
    if emit_casing:
        ys_raw.append(y_ext_cas)
        if use_int_cas:
            ys_raw.append(y_int_cas)
    if emit_threshold:
        ys_raw.extend((y_thr_0, y_thr_1))
    ys = _dedupe_sorted_ticks(ys_raw)

    zs_raw: list[float] = [-se, h - hh, h + we_z]
    if emit_casing and clap_h > 1e-5:
        zs_raw.append(h + clap_h)
    if emit_threshold:
        zs_raw.extend((thr_bot, thr_h))
    zs = _dedupe_sorted_ticks(zs_raw)

    nx, ny, nz = len(xs) - 1, len(ys) - 1, len(zs) - 1
    cell_mat: dict[tuple[int, int, int], int] = {}
    for ix in range(nx):
        xc = 0.5 * (xs[ix] + xs[ix + 1])
        in_clear_x = (-hw + jw <= xc <= hw - jw)
        in_rec_x = (-hw - we_x <= xc <= hw + we_x)
        in_cas_x = (-hw - clap_j <= xc <= hw + clap_j)
        for iy in range(ny):
            yc = 0.5 * (ys[iy] + ys[iy + 1])
            in_rec_y = (y_int <= yc <= y_ext)
            in_cas_ext_y = emit_casing and (y_ext_cas_in <= yc <= y_ext_cas)
            in_cas_int_y = use_int_cas and (y_int_cas <= yc <= y_int_cas_in)
            in_thr_y = emit_threshold and (y_thr_0 <= yc <= y_thr_1)
            for iz in range(nz):
                zc = 0.5 * (zs[iz] + zs[iz + 1])
                in_clear = in_clear_x and (zc <= h - hh)
                if emit_threshold and in_clear_x and in_thr_y and (thr_bot <= zc <= thr_h):
                    cell_mat[(ix, iy, iz)] = int(mat_threshold)
                elif in_rec_x and in_rec_y and (-se <= zc <= h + we_z) and not in_clear:
                    cell_mat[(ix, iy, iz)] = int(mat_frame)
                elif (
                    emit_casing
                    and in_cas_x
                    and (in_cas_ext_y or in_cas_int_y)
                    and (-se <= zc <= h + clap_h)
                    and not in_clear
                ):
                    cell_mat[(ix, iy, iz)] = int(mat_frame)

    bm_loc = bmesh.new()
    _emit_cell_grid_bmesh(bm_loc, xs, ys, zs, cell_mat, clean_coplanar_loops=True)
    bmesh.ops.transform(bm_loc, matrix=xf, verts=list(bm_loc.verts))
    quadflow.ensure_all_islands_outward(bm_loc)
    _copy_bmesh_into(bm_loc, bm)
    zs_w = [v.co.z for v in bm_loc.verts]
    bm_loc.free()

    opening.meta["casing_overlap"] = float(clap_j) if emit_casing else 0.0

    return {
        "portal_id": str(name or opening.name),
        "opening_id": str(opening.name),
        "opening_center": [round(float(c), 5) for c in opening.center],
        "opening_u_axis": [round(float(c), 5) for c in opening.u_axis],
        "opening_normal": [round(float(c), 5) for c in opening.normal_out],
        "opening_width": float(w),
        "opening_height": float(h),
        "wall_thickness": float(wt),
        "wall_embed": float(we),
        "sill_embed": float(se),
        "casing_overlap": float(clap_j) if emit_casing else 0.0,
        "min_z": min(zs_w) if zs_w else float(opening.z_sill - se),
        "max_z": max(zs_w) if zs_w else float(opening.z_head + max(we, clap_h)),
    }


def add_portal_frame(
    col: bpy.types.Collection,
    opening: OpeningRecord,
    name: str,
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    asset_set: str = "architecture_trim",
    sharp_angle: float = 35.0,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a standalone monolithic pure-quad portal frame object (`vf_arch_role='portal_frame'`)."""
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_thresh = mats.get("threshold", mats.get("sill"))
        if m_frame is not None:
            mat_list = [m for m in (m_frame, m_thresh) if m is not None]
            idx_f = 0
            idx_t = 1 if m_thresh is not None else 0
        else:
            mat_list = [m_thresh] if m_thresh is not None else None
            idx_f = idx_t = 0
    elif isinstance(mats, (list, tuple)):
        mat_list = [m for m in mats if m is not None] or None
        idx_f = 0
        idx_t = 1 if (mat_list and len(mat_list) > 1) else 0
    elif mats is not None:
        mat_list = [mats]
        idx_f = idx_t = 0
    else:
        mat_list = None
        idx_f = idx_t = 0

    bm = bmesh.new()
    info = add_portal_frame_bmesh(
        bm,
        opening,
        mat_frame=idx_f,
        mat_threshold=idx_t,
        name=name,
        **kwargs,
    )
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=mat_list,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    ob["vf_arch_role"] = "portal_frame"
    ob["vf_monolithic_frame"] = True
    ob["vf_detail_class"] = "secondary_prop"
    ob["vf_opening_id"] = str(info["opening_id"])
    ob["vf_opening_name"] = str(info["opening_id"])
    ob["vf_opening_center"] = list(info["opening_center"])
    ob["vf_opening_u_axis"] = list(info["opening_u_axis"])
    ob["vf_opening_normal"] = list(info["opening_normal"])
    ob["vf_opening_width"] = float(info["opening_width"])
    ob["vf_opening_height"] = float(info["opening_height"])
    ob["vf_wall_thickness"] = float(info["wall_thickness"])
    ob["vf_casing_overlap"] = float(info["casing_overlap"])
    return ob


def add_skylight_bmesh(
    bm: bmesh.types.BMesh,
    location: Sequence[float] = (0.0, 0.0, 0.0),
    *,
    width: float = 2.60,
    depth: float = 4.00,
    curb_h: float = 0.34,
    cap_h: float = 0.10,
    roof_embed: float = 0.04,
    wall_t: float = 0.08,
    cap_overhang: float = 0.045,
    mullion_cols: int = 1,
    mullion_rows: int = 3,
    mullion_w: float = 0.055,
    glass_t: float = 0.020,
    glass_embed: float = 0.018,
    yaw_rad: float = 0.0,
    mat_frame: int = 0,
    mat_glass: int = 1,
) -> dict[str, Any]:
    """Build ONE monolithic pure-quad skylight monitor (curb + flared rim cap + integrated cross
    mullions as 1 single `_emit_cell_grid_bmesh` island) + ONE embedded glazing sheet (`0` ZF).
    """
    w = max(0.30, float(width))
    d = max(0.30, float(depth))
    hw = 0.5 * w
    hd = 0.5 * d
    wt = min(max(0.030, float(wall_t)), w * 0.20, d * 0.20)
    ch = max(0.04, float(curb_h))
    caph = max(0.03, float(cap_h))
    re = max(0.0, float(roof_embed))
    ov = max(0.010, float(cap_overhang))

    clear_w = max(0.08, w - 2.0 * wt)
    clear_d = max(0.08, d - 2.0 * wt)
    n_x_muls = max(0, int(mullion_cols))
    n_y_muls = max(0, int(mullion_rows))
    mw_x = min(max(0.022, float(mullion_w)), clear_w / max(2, n_x_muls + 1) * 0.35)
    mw_y = min(max(0.022, float(mullion_w)), clear_d / max(2, n_y_muls + 1) * 0.35)

    mullion_x_ranges: list[tuple[float, float]] = []
    for ci in range(1, n_x_muls + 1):
        mx = -0.5 * clear_w + (ci / (n_x_muls + 1)) * clear_w
        mullion_x_ranges.append((mx - 0.5 * mw_x, mx + 0.5 * mw_x))

    mullion_y_ranges: list[tuple[float, float]] = []
    for ri in range(1, n_y_muls + 1):
        my = -0.5 * clear_d + (ri / (n_y_muls + 1)) * clear_d
        mullion_y_ranges.append((my - 0.5 * mw_y, my + 0.5 * mw_y))

    gt = max(0.006, min(float(glass_t), caph * 0.50))
    ge = max(0.012, min(float(glass_embed), wt + ov - 0.006))
    z_glass_mid = ch + 0.45 * caph
    z_glass_bot = z_glass_mid - 0.5 * gt
    z_glass_top = z_glass_mid + 0.5 * gt

    xs_raw: list[float] = [-hw - ov, -hw, -hw + wt, hw - wt, hw, hw + ov]
    for xa, xb in mullion_x_ranges:
        xs_raw.extend((xa, xb))
    xs = _dedupe_sorted_ticks(xs_raw)

    ys_raw: list[float] = [-hd - ov, -hd, -hd + wt, hd - wt, hd, hd + ov]
    for ya, yb in mullion_y_ranges:
        ys_raw.extend((ya, yb))
    ys = _dedupe_sorted_ticks(ys_raw)

    zs = _dedupe_sorted_ticks([-re, ch, ch + caph])

    nx, ny, nz = len(xs) - 1, len(ys) - 1, len(zs) - 1
    cell_mat: dict[tuple[int, int, int], int] = {}
    for ix in range(nx):
        xc = 0.5 * (xs[ix] + xs[ix + 1])
        in_clear_x = (-hw + wt <= xc <= hw - wt)
        in_curb_x = (-hw <= xc <= hw)
        in_cap_x = (-hw - ov <= xc <= hw + ov)
        in_mul_x = any(xa <= xc <= xb for xa, xb in mullion_x_ranges)
        for iy in range(ny):
            yc = 0.5 * (ys[iy] + ys[iy + 1])
            in_clear_y = (-hd + wt <= yc <= hd - wt)
            in_curb_y = (-hd <= yc <= hd)
            in_cap_y = (-hd - ov <= yc <= hd + ov)
            in_mul_y = any(ya <= yc <= yb for ya, yb in mullion_y_ranges)
            in_daylight = in_clear_x and in_clear_y
            for iz in range(nz):
                zc = 0.5 * (zs[iz] + zs[iz + 1])
                solid = False
                if zc < ch:
                    if in_curb_x and in_curb_y and not in_daylight:
                        solid = True
                else:
                    if in_cap_x and in_cap_y and not in_daylight:
                        solid = True
                    elif in_daylight and (in_mul_x or in_mul_y):
                        solid = True
                if solid:
                    cell_mat[(ix, iy, iz)] = int(mat_frame)

    bm_loc = bmesh.new()
    _emit_cell_grid_bmesh(bm_loc, xs, ys, zs, cell_mat, clean_coplanar_loops=True)

    quadflow.add_box_bounds(
        bm_loc,
        -(0.5 * clear_w + ge), 0.5 * clear_w + ge,
        -(0.5 * clear_d + ge), 0.5 * clear_d + ge,
        z_glass_bot, z_glass_top,
        mat_idx=int(mat_glass),
        bevel=0.0,
    )

    xf = Matrix.Translation(Vector(location)) @ Matrix.Rotation(float(yaw_rad), 4, "Z")
    bmesh.ops.transform(bm_loc, matrix=xf, verts=list(bm_loc.verts))
    quadflow.ensure_all_islands_outward(bm_loc)
    _copy_bmesh_into(bm_loc, bm)
    zs_w = [v.co.z for v in bm_loc.verts]
    bm_loc.free()

    return {
        "width": float(w),
        "depth": float(d),
        "curb_h": float(ch),
        "cap_h": float(caph),
        "glass_embed": float(ge),
        "mullion_cols": int(n_x_muls),
        "mullion_rows": int(n_y_muls),
        "min_z": min(zs_w) if zs_w else float(location[2] - re),
        "max_z": max(zs_w) if zs_w else float(location[2] + ch + caph),
    }


def add_skylight(
    col: bpy.types.Collection,
    name: str,
    location: Sequence[float] = (0.0, 0.0, 0.0),
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    asset_set: str = "architecture_glazing",
    sharp_angle: float = 35.0,
    separate_glass: bool = True,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a standalone monolithic pure-quad skylight monitor object (`vf_arch_role='skylight'`).

    When `separate_glass=True` (default), extracts the skylight glazing into a separate `<name>_Glass`
    Mesh object (`sc_role='glass'`, `vf_window_role='glass'`, `vf_parent_window=name`) linked into `col`.
    """
    m_frame = None
    m_glass = None
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_glass = mats.get("glass")
        mat_list = [m for m in (m_frame, m_glass) if m is not None] or None
        idx_f, idx_g = 0, (1 if (m_frame is not None and m_glass is not None) else 0)
    elif isinstance(mats, (list, tuple)):
        mat_list = [m for m in mats if m is not None] or None
        m_frame = mat_list[0] if mat_list else None
        m_glass = mat_list[1] if (mat_list and len(mat_list) > 1) else None
        idx_f, idx_g = 0, (1 if (mat_list and len(mat_list) > 1) else 0)
    elif mats is not None:
        m_frame = mats
        mat_list = [mats]
        idx_f = idx_g = 0
    else:
        mat_list = None
        idx_f = idx_g = 0

    bm = bmesh.new()
    info = add_skylight_bmesh(
        bm,
        location=location,
        mat_frame=0 if separate_glass else idx_f,
        mat_glass=1 if separate_glass else idx_g,
        **kwargs,
    )
    bm_glass = _split_bmesh_by_material_index(bm, 1) if separate_glass else None
    frame_mats = ([m_frame] if m_frame is not None else None) if separate_glass else mat_list
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=frame_mats,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    ob["vf_arch_role"] = "skylight"
    ob["vf_monolithic_frame"] = True
    ob["vf_window_role"] = "skylight"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_skylight_bounds_z"] = [round(info["min_z"], 5), round(info["max_z"], 5)]
    if bm_glass is not None:
        _create_separate_glass_object(
            bm_glass,
            ob,
            col,
            glass_mat=m_glass,
            glass_name=f"{name}_Glass",
            window_role="glass",
            arch_role="glass",
            parent_tag="vf_parent_window",
            asset_set="glazing",
            sharp_angle=float(sharp_angle),
        )
    return ob


def _extend_open_fp_2d(fp: Footprint2D, ext_start: float, ext_end: float) -> Footprint2D:
    """Extend an open `Footprint2D` tangentially at start (`ext_start`) and end (`ext_end`)."""
    pts = list(fp.points)
    if len(pts) < 2:
        return fp
    p0 = Vector(pts[0])
    p1 = Vector(pts[1])
    t0 = (p1 - p0).normalized() if (p1 - p0).length > 1e-9 else Vector((1.0, 0.0))
    pn_1 = Vector(pts[-2])
    pn = Vector(pts[-1])
    t1 = (pn - pn_1).normalized() if (pn - pn_1).length > 1e-9 else Vector((1.0, 0.0))
    out: list[tuple[float, float]] = []
    if ext_start > 1e-6:
        ps = p0 - t0 * float(ext_start)
        out.append((ps.x, ps.y))
    out.extend(pts)
    if ext_end > 1e-6:
        pe = pn + t1 * float(ext_end)
        out.append((pe.x, pe.y))
    return Footprint2D(out, closed=False, is_ccw=fp.is_ccw)


def _auto_curtain_mullion_s(fp_mid: Footprint2D, spacing: float, min_end_margin: float, at_corners: bool) -> list[float]:
    """Compute architecturally balanced intermediate vertical mullion arc-lengths along straight/curved runs."""
    total_l = fp_mid.total_length
    if total_l <= 2.0 * min_end_margin + 0.25:
        return []
    n = len(fp_mid.points)
    # Identify straight-to-curve transition breakpoints where consecutive segment angles change significantly
    anchor_s: list[float] = [0.0]
    if at_corners and n > 2:
        edge_dirs = []
        for i in range(n - 1):
            v = Vector(fp_mid.points[i + 1]) - Vector(fp_mid.points[i])
            edge_dirs.append(v.normalized() if v.length > 1e-8 else Vector((1.0, 0.0)))
        edge_lens = [fp_mid.s_coords[i + 1] - fp_mid.s_coords[i] for i in range(n - 1)]
        for i in range(1, n - 1):
            # Transition between a long straight edge (>= 0.45 m) and short arc chord (or sharp corner > 20 deg)
            ang = math.acos(max(-1.0, min(1.0, edge_dirs[i - 1].dot(edge_dirs[i]))))
            is_len_jump = (edge_lens[i - 1] > 0.45 and edge_lens[i] < 0.35) or (
                edge_lens[i] > 0.45 and edge_lens[i - 1] < 0.35
            )
            if ang > math.radians(20.0) or is_len_jump:
                sv = fp_mid.s_coords[i]
                if sv - anchor_s[-1] > 0.25 and total_l - sv > 0.25:
                    anchor_s.append(sv)
    anchor_s.append(total_l)

    out_s: list[float] = []
    sp = max(0.35, float(spacing))
    for k in range(len(anchor_s) - 1):
        sa, sb = anchor_s[k], anchor_s[k + 1]
        span = sb - sa
        if k > 0 and min_end_margin < sa < total_l - min_end_margin:
            out_s.append(sa)
        n_div = max(1, int(round(span / sp)))
        for j in range(1, n_div):
            sv = sa + (j / n_div) * span
            if min_end_margin < sv < total_l - min_end_margin:
                out_s.append(sv)

    out_s.sort()
    dedup: list[float] = []
    for sv in out_s:
        if not dedup or (sv - dedup[-1]) > 0.14:
            dedup.append(sv)
    return dedup


def _add_oriented_post(
    bm: bmesh.types.BMesh,
    p_mid_2d: Vector,
    tang_2d: Vector,
    nrm_out_2d: Vector,
    t_min: float,
    t_max: float,
    n_min: float,
    n_max: float,
    z_min: float,
    z_max: float,
    *,
    mat_idx: int = 0,
    bevel: float = 0.002,
) -> None:
    """Append a strictly right-handed vertical mullion/jamb box aligned to `(tang_2d, nrm_out_2d, +Z)`."""
    n3 = Vector((float(nrm_out_2d.x), float(nrm_out_2d.y), 0.0)).normalized()
    z3 = Vector((0.0, 0.0, 1.0))
    x3 = n3.cross(z3).normalized()
    # Map local t_axis along x3 (flipping t range if tang_2d points opposite x3 so det == +1!)
    t3 = Vector((float(tang_2d.x), float(tang_2d.y), 0.0)).normalized()
    t_sign = 1.0 if t3.dot(x3) >= 0.0 else -1.0
    xa, xb = t_sign * t_min, t_sign * t_max
    x_lo, x_hi = min(xa, xb), max(xa, xb)

    bm_p = bmesh.new()
    quadflow.add_box_bounds(
        bm_p, x_lo, x_hi, n_min, n_max, z_min, z_max,
        mat_idx=mat_idx, bevel=bevel, bevel_segments=1,
    )
    xf = Matrix((
        (x3.x, n3.x, 0.0, float(p_mid_2d.x)),
        (x3.y, n3.y, 0.0, float(p_mid_2d.y)),
        (0.0,  0.0,  1.0, 0.0),
        (0.0,  0.0,  0.0, 1.0),
    ))
    bmesh.ops.transform(bm_p, matrix=xf, verts=list(bm_p.verts))
    quadflow.ensure_all_islands_outward(bm_p)
    _copy_bmesh_into(bm_p, bm)
    bm_p.free()


def add_curtain_wall_bmesh(
    bm: bmesh.types.BMesh,
    opening: OpeningRecord,
    *,
    frame_t: float = 0.056,
    frame_d: float | None = None,
    wall_embed: float = 0.020,
    jamb_w: float = 0.056,
    mullion_w: float = 0.052,
    mullion_d: float | None = None,
    mullion_spacing: float | None = 1.28,
    mullion_s: Sequence[float] | None = None,
    mullions_at_corners: bool = True,
    transom_z: float | Sequence[float] | None = None,
    transom_h: float = 0.064,
    transom_d: float | None = None,
    emit_casing: bool = True,
    casing_overlap: float = 0.022,
    casing_proj: float = 0.018,
    emit_sill_casing: bool = True,
    glass_t: float = 0.014,
    glass_embed: float = 0.012,
    bevel: float = 0.002,
    mat_frame: int = 0,
    mat_glass: int = 1,
    name: str | None = None,
) -> dict[str, Any]:
    """Build a gap-free monolithic pure-quad straight OR curved curtain wall strictly from `OpeningRecord`.

    Engineering guarantees:
      - Works seamlessly on BOTH straight openings AND continuous curved `OpeningRecord.arc_spec`
        openings (e.g., Streamline Moderne wrap-around corners!).
      - Start/end jambs + continuous sill & head + integrated ext/int casing flanges + ALL
        intermediate vertical mullions + ALL horizontal transoms are unified into ONE single
        pure-quad 2-manifold monolithic curvilinear frame island via `_emit_cell_grid_bmesh`
        (`0` separate corner post boxes, `0` casing overlap ledges, `0` diagonal bevel twist!).
      - Continuous swept glazing pane embeds `>= 12 mm` inside BOTH end jambs, sill, and head.
    """
    if not isinstance(opening, OpeningRecord):
        raise TypeError("add_curtain_wall_bmesh requires a real OpeningRecord from WallShellBuilder.")

    is_curved = bool(opening.arc_spec and opening.arc_spec.get("pts_out") and opening.arc_spec.get("pts_in"))
    if is_curved:
        pts_out_2d = [(float(p.x), float(p.y)) for p in opening.arc_spec["pts_out"]]
        pts_in_2d = [(float(p.x), float(p.y)) for p in opening.arc_spec["pts_in"]]
    else:
        pts_out_2d = [
            (float(opening.p_left_out.x), float(opening.p_left_out.y)),
            (float(opening.p_right_out.x), float(opening.p_right_out.y)),
        ]
        pts_in_2d = [
            (float(opening.p_left_in.x), float(opening.p_left_in.y)),
            (float(opening.p_right_in.x), float(opening.p_right_in.y)),
        ]

    n_pts = min(len(pts_out_2d), len(pts_in_2d))
    if n_pts < 2:
        raise ValueError(f"Opening {opening.name!r} has insufficient path points for curtain wall.")
    pts_out_2d = pts_out_2d[:n_pts]
    pts_in_2d = pts_in_2d[:n_pts]
    pts_mid_2d = [(0.5 * (po[0] + pi[0]), 0.5 * (po[1] + pi[1])) for po, pi in zip(pts_out_2d, pts_in_2d)]

    # Verify outward normal sign so +d_out ALWAYS points toward exterior wall face!
    d_oi = Vector((pts_out_2d[0][0] - pts_in_2d[0][0], pts_out_2d[0][1] - pts_in_2d[0][1]))
    n_test = _edge_outward_normal_2d(pts_mid_2d[0], pts_mid_2d[1], ccw=True)
    is_ccw = (d_oi.dot(n_test) >= 0.0)
    fp_mid = Footprint2D(pts_mid_2d, closed=False, is_ccw=is_ccw)
    L_mid = fp_mid.total_length

    wt = float(opening.wall_t)
    z0, z1 = float(opening.z_sill), float(opening.z_head)
    h = z1 - z0
    ft = min(max(0.036, float(frame_t)), h * 0.20)
    jw = min(max(0.044, float(jamb_w)), L_mid * 0.25)
    fd = max(wt + 0.014, float(frame_d) if frame_d is not None else (wt + 0.020))
    clap = max(0.024, float(casing_overlap), float(wall_embed))
    # Unify masonry receptor embed (`we`) with `casing_overlap` when casing is enabled AND seat casing
    # strictly outward from `±0.5*fd` -> eliminates 4 mm coplanar casing strips that exploded curtain walls to 22k+ tris!
    we = clap if emit_casing else max(0.020, float(wall_embed))
    cproj = max(float(casing_proj), 0.5 * (fd - wt) + 0.014)
    md = min(wt * 0.72, fd - 0.024) if mullion_d is None else max(0.034, min(float(mullion_d), fd - 0.014))
    td = md if transom_d is None else max(0.028, min(float(transom_d), md))
    g_emb = max(0.012, min(float(glass_embed), min(jw, ft) - 0.008))
    gt = max(0.006, min(float(glass_t), min(td, md) - 0.008))

    # Horizontal transom elevations (`transom_z`)
    t_zs: list[float] = []
    if transom_z is not None:
        if isinstance(transom_z, (int, float)):
            t_zs = [float(transom_z)]
        else:
            t_zs = [float(v) for v in transom_z]
    t_zs = [zv for zv in t_zs if (z0 + ft + 0.06) < zv < (z1 - ft - 0.06)]
    hth = 0.5 * max(0.028, float(transom_h))
    transom_z_ranges = [(zv - hth, zv + hth) for zv in t_zs]

    # Intermediate vertical mullion stations (`mullion_s` or auto-spaced)
    end_guard = max(jw + 0.14, 0.22)
    if mullion_s is not None:
        m_positions = [float(sv) for sv in mullion_s if end_guard < float(sv) < (L_mid - end_guard)]
    elif mullion_spacing is not None and float(mullion_spacing) > 0.15:
        m_positions = _auto_curtain_mullion_s(fp_mid, float(mullion_spacing), end_guard, bool(mullions_at_corners))
    else:
        m_positions = []
    hmw = 0.5 * max(0.024, float(mullion_w))
    mullion_s_ranges = [(sv - hmw, sv + hmw) for sv in m_positions]

    # 1. Build extended curvilinear path `fp_ext` covering `s in [-ext_s .. L_mid + ext_s]`
    ext_s = clap if emit_casing else we
    fp_ext = _extend_open_fp_2d(fp_mid, ext_s, ext_s)
    n_ext = len(fp_ext.points)
    pts_ext = [Vector(p) for p in fp_ext.points]
    edge_tangs: list[Vector] = []
    edge_norms: list[Vector] = []
    for ei in range(n_ext - 1):
        dv = pts_ext[ei + 1] - pts_ext[ei]
        edge_tangs.append(dv.normalized() if dv.length > 1e-9 else Vector((1.0, 0.0)))
        edge_norms.append(_edge_outward_normal_2d(fp_ext.points[ei], fp_ext.points[ei + 1], ccw=fp_ext.is_ccw))

    min_dot = 0.25
    vert_miters: list[tuple[Vector, float]] = []
    for vi in range(n_ext):
        if vi == 0:
            vert_miters.append((edge_norms[0], 1.0))
        elif vi == n_ext - 1:
            vert_miters.append((edge_norms[-1], 1.0))
        else:
            bis = edge_norms[vi - 1] + edge_norms[vi]
            if bis.length < 1e-6:
                vert_miters.append((edge_norms[vi], 1.0))
            else:
                m2 = bis.normalized()
                k2 = 1.0 / max(m2.dot(edge_norms[vi - 1]), min_dot)
                vert_miters.append((m2, k2))

    # 2. Collect strictly increasing `(s_ticks, d_ticks, z_ticks)`
    s_raw: list[float] = [-we, jw, L_mid - jw, L_mid + we]
    if emit_casing:
        s_raw.extend((-clap, L_mid + clap))
    for si in fp_mid.s_coords[1:-1]:
        if -we < si < L_mid + we:
            s_raw.append(float(si))
    for sa, sb in mullion_s_ranges:
        s_raw.extend((sa, sb))
    s_ticks = _dedupe_sorted_ticks(s_raw, tol=1e-4)

    y_cas_in = 0.5 * fd
    d_raw: list[float] = [-0.5 * fd, 0.5 * fd]
    if emit_casing:
        d_raw.extend((-0.5 * wt - cproj, 0.5 * wt + cproj))
    if mullion_s_ranges:
        d_raw.extend((-0.5 * md, 0.5 * md))
    if transom_z_ranges:
        d_raw.extend((-0.5 * td, 0.5 * td))
    d_ticks = _dedupe_sorted_ticks(d_raw)

    z_raw: list[float] = [z0 - we, z0 + ft, z1 - ft, z1 + we]
    if emit_casing:
        z_raw.append(z1 + clap)
        z_raw.append((z0 - clap) if emit_sill_casing else z0)
    for za, zb in transom_z_ranges:
        z_raw.extend((za, zb))
    z_ticks = _dedupe_sorted_ticks(z_raw)

    # Precompute per-edge perpendicular vs mitered-lerp strategy so straight mullions stay 100% square
    # while curved/mitered bends stay 100% fold-free!
    d_max_abs = max(abs(d_ticks[0]), abs(d_ticks[-1]))
    s_ext_coords = fp_ext.s_coords
    edge_use_perp: list[bool] = []
    for ei in range(n_ext - 1):
        sa_e, sb_e = s_ext_coords[ei], s_ext_coords[ei + 1]
        m0, k0 = vert_miters[ei]
        m1, k1 = vert_miters[ei + 1]
        intr0 = abs((m0 * k0).dot(edge_tangs[ei])) * d_max_abs
        intr1 = abs((m1 * k1).dot(edge_tangs[ei])) * d_max_abs
        ok_perp = True
        for sv in s_ticks:
            se = sv + ext_s
            if (sa_e + 1e-4) < se < (sb_e - 1e-4):
                if (se - sa_e) <= (intr0 + 0.005) or (sb_e - se) <= (intr1 + 0.005):
                    ok_perp = False
                    break
        edge_use_perp.append(ok_perp)

    def _map_curvilinear_pt(s_val: float, d_val: float, z_val: float) -> Vector:
        se = max(0.0, min(fp_ext.total_length, float(s_val) + ext_s))
        for ei in range(n_ext - 1):
            sa_e = s_ext_coords[ei]
            sb_e = s_ext_coords[ei + 1]
            if se <= sb_e + 1e-6 or ei == n_ext - 2:
                seg_l = max(1e-9, sb_e - sa_e)
                t = max(0.0, min(1.0, (se - sa_e) / seg_l))
                m0, k0 = vert_miters[ei]
                m1, k1 = vert_miters[ei + 1]
                p0_d = pts_ext[ei] + m0 * (d_val * k0)
                p1_d = pts_ext[ei + 1] + m1 * (d_val * k1)
                if t <= 1e-6:
                    p2 = p0_d
                elif t >= 1.0 - 1e-6:
                    p2 = p1_d
                elif edge_use_perp[ei]:
                    p2 = pts_ext[ei] + edge_tangs[ei] * (se - sa_e) + edge_norms[ei] * d_val
                else:
                    p2 = p0_d.lerp(p1_d, t)
                return Vector((p2.x, p2.y, float(z_val)))
        p_last = pts_ext[-1] + vert_miters[-1][0] * (d_val * vert_miters[-1][1])
        return Vector((p_last.x, p_last.y, float(z_val)))

    # 3. Populate ONE monolithic shared-vertex curvilinear frame cell grid
    ns, nd, nz = len(s_ticks) - 1, len(d_ticks) - 1, len(z_ticks) - 1
    cz_bot = (z0 - clap) if emit_sill_casing else z0
    y_fd_half = 0.5 * fd
    y_md_half = 0.5 * md
    y_td_half = 0.5 * td
    y_cas_half = 0.5 * wt + cproj

    cell_mat: dict[tuple[int, int, int], int] = {}
    for is_ in range(ns):
        sc = 0.5 * (s_ticks[is_] + s_ticks[is_ + 1])
        in_daylight_s = (jw <= sc <= L_mid - jw)
        in_rec_s = (-we <= sc <= L_mid + we)
        in_cas_s = (-clap <= sc <= L_mid + clap)
        in_mul_s = any(sa <= sc <= sb for sa, sb in mullion_s_ranges)
        for id_ in range(nd):
            dc = 0.5 * (d_ticks[id_] + d_ticks[id_ + 1])
            in_rec_d = (-y_fd_half <= dc <= y_fd_half)
            in_cas_d = emit_casing and (
                (y_cas_in <= dc <= y_cas_half) or (-y_cas_half <= dc <= -y_cas_in)
            )
            in_mul_d = (-y_md_half <= dc <= y_md_half)
            in_trn_d = (-y_td_half <= dc <= y_td_half)
            for iz_ in range(nz):
                zc = 0.5 * (z_ticks[iz_] + z_ticks[iz_ + 1])
                in_daylight_z = (z0 + ft <= zc <= z1 - ft)
                in_daylight = in_daylight_s and in_daylight_z
                solid = False
                # Perimeter jambs, sill, head
                if in_rec_s and in_rec_d and (z0 - we <= zc <= z1 + we) and not in_daylight:
                    solid = True
                # Integrated exterior & interior casing flanges
                elif in_cas_s and in_cas_d and (cz_bot <= zc <= z1 + clap):
                    if emit_sill_casing:
                        if not in_daylight:
                            solid = True
                    else:
                        if (not in_daylight_s) or (zc >= z1 - ft):
                            solid = True
                # Welded intermediate vertical mullions & horizontal transoms
                elif in_daylight:
                    if in_mul_s and in_mul_d:
                        solid = True
                    elif in_trn_d and any(za <= zc <= zb for za, zb in transom_z_ranges):
                        solid = True
                if solid:
                    cell_mat[(is_, id_, iz_)] = int(mat_frame)

    bm_fr = bmesh.new()
    _emit_cell_grid_bmesh(
        bm_fr,
        s_ticks,
        d_ticks,
        z_ticks,
        cell_mat,
        transform_pt=_map_curvilinear_pt,
        clean_coplanar_loops=True,
    )
    quadflow.ensure_all_islands_outward(bm_fr)
    _copy_bmesh_into(bm_fr, bm)
    bm_fr.free()

    # 4. Continuous Swept Glazing Pane strictly embedded `>= 12 mm` inside jambs, sill & head!
    s_gl0 = max(0.0, jw - g_emb)
    s_gl1 = min(L_mid, L_mid - jw + g_emb)
    if s_gl1 > s_gl0 + 0.02:
        fp_gl = fp_mid.extract_subpath(s_gl0, s_gl1)
        z_gl0 = z0 + ft - g_emb
        z_gl1 = z1 - ft + g_emb
        if z_gl1 > z_gl0 + 0.02:
            hgt = 0.5 * gt
            sweep_profile_along_path(
                bm, fp_gl,
                [(-hgt, z_gl0), (hgt, z_gl0), (hgt, z_gl1), (-hgt, z_gl1)],
                closed_path=False, closed_profile=True, up_lock="+Z", mat_idx=mat_glass, cap_ends=True, z_base=0.0,
            )

    opening.meta["casing_overlap"] = float(clap) if emit_casing else 0.0

    arc_pts_out = [[round(p[0], 5), round(p[1], 5)] for p in pts_mid_2d] if is_curved else None
    return {
        "window_id": str(name or opening.name),
        "window_role": "curtain_wall",
        "monolithic_frame": True,
        "opening_id": str(opening.name),
        "opening_center": [round(float(c), 5) for c in opening.center],
        "opening_u_axis": [round(float(c), 5) for c in opening.u_axis],
        "opening_normal": [round(float(c), 5) for c in opening.normal_out],
        "opening_width": float(opening.width),
        "opening_height": float(opening.height),
        "wall_thickness": float(wt),
        "wall_embed": float(we),
        "glass_embed": float(g_emb),
        "mullion_count": len(m_positions) + 2,
        "arc_pts": arc_pts_out,
    }


def add_curtain_wall(
    col: bpy.types.Collection,
    opening: OpeningRecord,
    name: str,
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | None = None,
    detail_tier: str | dict[str, Any] = "standard",
    asset_set: str = "architecture_glazing",
    sharp_angle: float = 32.0,
    separate_glass: bool = True,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a standalone, quad-clean, QA-tagged gap-free curtain wall object (`vf_window_role='curtain_wall'`).

    When `separate_glass=True` (default), extracts the glazing pane into a separate `<name>_Glass`
    Mesh object (`sc_role='glass'`, `vf_window_role='glass'`, `vf_parent_window=name`) linked into
    `col` so the curtain-wall frame stays 100% opaque and glass stays cleanly transparent in Blender, GLB & Roblox Studio.
    """
    m_frame = None
    m_glass = None
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_glass = mats.get("glass")
        mat_list = [m for m in (m_frame, m_glass) if m is not None] or None
        idx_f, idx_g = 0, (1 if (m_frame is not None and m_glass is not None) else 0)
    elif isinstance(mats, (list, tuple)):
        mat_list = [m for m in mats if m is not None] or None
        m_frame = mat_list[0] if mat_list else None
        m_glass = mat_list[1] if (mat_list and len(mat_list) > 1) else None
        idx_f, idx_g = 0, (1 if (mat_list and len(mat_list) > 1) else 0)
    elif mats is not None:
        m_frame = mats
        mat_list = [mats]
        idx_f = idx_g = 0
    else:
        mat_list = None
        idx_f = idx_g = 0

    bm = bmesh.new()
    info = add_curtain_wall_bmesh(
        bm,
        opening,
        mat_frame=0 if separate_glass else idx_f,
        mat_glass=1 if separate_glass else idx_g,
        name=name,
        **kwargs,
    )
    bm_glass = _split_bmesh_by_material_index(bm, 1) if separate_glass else None
    frame_mats = ([m_frame] if m_frame is not None else None) if separate_glass else mat_list
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=frame_mats,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
    )
    tag_window_metadata(ob, info)
    if bm_glass is not None:
        _create_separate_glass_object(
            bm_glass,
            ob,
            col,
            glass_mat=m_glass,
            glass_name=f"{name}_Glass",
            window_role="glass",
            arch_role="glass",
            parent_tag="vf_parent_window",
            asset_set="glazing",
            sharp_angle=float(sharp_angle),
        )
    return ob


# ---------------------------------------------------------------------------
# Watertight Site Pavement & Multi-Region Ground Slab Helpers
# ---------------------------------------------------------------------------

def add_site_pavement_slab(
    bm: bmesh.types.BMesh,
    polygon_2d: Footprint2D | Sequence[Any],
    z_top: float,
    *,
    thickness: float = 0.16,
    z_bot: float | None = None,
    expand: float = 0.0,
    mat_top: int = 0,
    mat_bot: int = 0,
    mat_side: int = 0,
    uv_scale: float = 0.25,
) -> list[bmesh.types.BMVert]:
    """Extrude ONE watertight site pavement slab (road, sidewalk, curb, or apron) into `bm`.

    Accepts a closed `Footprint2D`, a polygon sequence `[(x, y), ...]`, or an axis-aligned
    4-tuple `(x0, x1, y0, y1)`. Uses `Footprint2D.extrude_slab` for ear-clipped manifold caps.
    """
    if isinstance(polygon_2d, Footprint2D):
        fp = polygon_2d if polygon_2d.closed else Footprint2D(polygon_2d.points, closed=True)
    elif (
        isinstance(polygon_2d, (tuple, list))
        and len(polygon_2d) == 4
        and all(isinstance(v, (int, float)) for v in polygon_2d)
    ):
        x0, x1, y0, y1 = (
            min(float(polygon_2d[0]), float(polygon_2d[1])),
            max(float(polygon_2d[0]), float(polygon_2d[1])),
            min(float(polygon_2d[2]), float(polygon_2d[3])),
            max(float(polygon_2d[2]), float(polygon_2d[3])),
        )
        fp = Footprint2D([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], closed=True)
    else:
        pts = [(float(p[0]), float(p[1])) for p in polygon_2d]
        fp = Footprint2D(pts, closed=True)

    zt = float(z_top)
    zb = float(z_bot) if z_bot is not None else (zt - max(0.02, float(thickness)))
    return fp.extrude_slab(
        bm,
        zb,
        zt,
        inset=-float(expand),
        mat_top=int(mat_top),
        mat_bot=int(mat_bot),
        mat_side=int(mat_side),
        uv_scale=float(uv_scale),
    )


def _add_sloped_pavement_ramp_bmesh(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z_bot: float,
    slope_axis: str,
    z_start: float,
    z_end: float,
    *,
    mat_top: int = 0,
    mat_side: int = 0,
    mat_bot: int = 0,
) -> list[bmesh.types.BMVert]:
    """Emit ONE watertight 6-quad sloped driveway/apron wedge from `z_start` to `z_end`."""
    xa, xb = min(float(x0), float(x1)), max(float(x0), float(x1))
    ya, yb = min(float(y0), float(y1)), max(float(y0), float(y1))
    zb = float(z_bot)
    axis_low = str(slope_axis).strip().lower()
    if axis_low == "x":
        z00, z10, z11, z01 = float(z_start), float(z_end), float(z_end), float(z_start)
    else:
        z00, z10, z11, z01 = float(z_start), float(z_start), float(z_end), float(z_end)

    v_b = [
        bm.verts.new((xa, ya, zb)),
        bm.verts.new((xb, ya, zb)),
        bm.verts.new((xb, yb, zb)),
        bm.verts.new((xa, yb, zb)),
    ]
    v_t = [
        bm.verts.new((xa, ya, z00)),
        bm.verts.new((xb, ya, z10)),
        bm.verts.new((xb, yb, z11)),
        bm.verts.new((xa, yb, z01)),
    ]
    faces: list[bmesh.types.BMFace] = []
    ft = bm.faces.new((v_t[0], v_t[1], v_t[2], v_t[3]))
    ft.material_index = int(mat_top)
    faces.append(ft)
    fb = bm.faces.new((v_b[0], v_b[3], v_b[2], v_b[1]))
    fb.material_index = int(mat_bot)
    faces.append(fb)
    for k in range(4):
        kn = (k + 1) % 4
        fs = bm.faces.new((v_b[k], v_b[kn], v_t[kn], v_t[k]))
        fs.material_index = int(mat_side)
        faces.append(fs)

    if quadflow._island_signed_volume(bm.verts, faces) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=faces)
    for f in faces:
        f.normal_update()
    quadflow._apply_uv_rect_to_faces(bm, faces, "UVMap")
    return v_b + v_t


def weld_t_junctions_bmesh(bm: bmesh.types.BMesh, tol: float = 1e-4) -> int:
    """Iteratively resolve open-boundary T-junctions in `bm` so adjacent slabs weld with 0 non-manifold edges.

    Finds any open boundary edge (`len(e.link_faces) == 1`) containing an exterior/boundary vertex
    strictly within `(0.001..0.999)` collinear distance (`<= tol`), subdivides the edge at that
    parameter, and runs `bmesh.ops.remove_doubles(..., dist=tol)` on boundary vertices.
    """
    t_tol = max(1e-7, float(tol))
    splits_total = 0

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    init_b_verts = list({v for e in bm.edges if len(e.link_faces) == 1 for v in e.verts})
    if not init_b_verts:
        return 0
    bmesh.ops.remove_doubles(bm, verts=init_b_verts, dist=t_tol)

    for _ in range(64):
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        boundary_edges = [e for e in bm.edges if len(e.link_faces) == 1]
        if not boundary_edges:
            break
        boundary_verts = list({v for e in boundary_edges for v in e.verts})
        if len(boundary_verts) < 3:
            break

        split_ops: list[tuple[bmesh.types.BMEdge, bmesh.types.BMVert, float]] = []
        for e in boundary_edges:
            v0, v1 = e.verts[0], e.verts[1]
            a = v0.co
            b = v1.co
            ab = b - a
            ab_len2 = ab.length_squared
            if ab_len2 <= (2.0 * t_tol) ** 2:
                continue
            ab_len = math.sqrt(ab_len2)
            xmin, xmax = min(a.x, b.x) - t_tol, max(a.x, b.x) + t_tol
            ymin, ymax = min(a.y, b.y) - t_tol, max(a.y, b.y) + t_tol
            zmin, zmax = min(a.z, b.z) - t_tol, max(a.z, b.z) + t_tol

            best_t: float | None = None
            for v in boundary_verts:
                if v == v0 or v == v1:
                    continue
                p = v.co
                if not (xmin <= p.x <= xmax and ymin <= p.y <= ymax and zmin <= p.z <= zmax):
                    continue
                t = (p - a).dot(ab) / ab_len2
                if not (0.001 < t < 0.999):
                    continue
                if t * ab_len <= t_tol or (1.0 - t) * ab_len <= t_tol:
                    continue
                if ((a + ab * t) - p).length <= t_tol:
                    if best_t is None or t < best_t:
                        best_t = t
            if best_t is not None:
                split_ops.append((e, v0, best_t))

        if not split_ops:
            break

        did_split = False
        for e, v0, t_val in split_ops:
            if not e.is_valid or len(e.link_faces) != 1:
                continue
            bmesh.utils.edge_split(e, v0, t_val)
            splits_total += 1
            did_split = True

        if not did_split:
            break
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        cur_b_verts = list({v for e in bm.edges if len(e.link_faces) == 1 for v in e.verts})
        if cur_b_verts:
            bmesh.ops.remove_doubles(bm, verts=cur_b_verts, dist=t_tol)

    return splits_total


def build_watertight_pavement_regions(
    col: bpy.types.Collection | None,
    regions: Sequence[dict[str, Any]],
    name: str = "Site_Pavement",
    *,
    base_bounds: tuple[float, float, float, float] | None = None,
    base_polygon: Footprint2D | Sequence[tuple[float, float]] | None = None,
    base_z_top: float = 0.0,
    base_z_bot: float | None = None,
    base_thickness: float = 0.20,
    base_mat_idx: int = 0,
    seam_snap_tol: float = 0.040,
    subbase_embed: float = 0.015,
    mats: Sequence[bpy.types.Material | None] | None = None,
    asset_set: str = "site_pavement",
    bm: bmesh.types.BMesh | None = None,
) -> bpy.types.Object | dict[str, Any]:
    """Build watertight multi-region site pavement (road, curbs, sidewalks, aprons, ramps).

    Engineering guarantees:
      - Axis-aligned flat pavement regions (plus optional `base_bounds` roadbed) are fused into
        ONE shared-vertex pure-quad 2-manifold solid via `_emit_cell_grid_bmesh` — eliminating
        internal back-to-back faces, coplanar Z-fighting, narrow seam trenches (`1.5..35 mm`),
        and enclosed void pits across stepped sidewalks, curbs, and aprons!
      - Automatically snaps accidental narrow gaps (`0 < gap <= seam_snap_tol`) between adjacent
        rectangular regions flush to their shared boundary before grid emission.
      - Supports optional curved/polygonal `Footprint2D` regions and sloped driveway ramps
        anchored solidly into the sub-base (`subbase_embed >= 15 mm`).
      - In object mode (`col is not None, bm is None`), tags `vf_arch_role='site_ground'` and
        preserves clean hard-surface quads (`0` ngons).
    """
    bm_target = bm if bm is not None else bmesh.new()

    rect_regions: list[dict[str, Any]] = []
    poly_regions: list[dict[str, Any]] = []
    ramp_regions: list[dict[str, Any]] = []

    if base_bounds is not None:
        bx0, bx1, by0, by1 = (
            min(float(base_bounds[0]), float(base_bounds[1])),
            max(float(base_bounds[0]), float(base_bounds[1])),
            min(float(base_bounds[2]), float(base_bounds[3])),
            max(float(base_bounds[2]), float(base_bounds[3])),
        )
        rect_regions.append({
            "x0": bx0, "x1": bx1, "y0": by0, "y1": by1,
            "z_top": float(base_z_top),
            "mat_top": int(base_mat_idx),
            "mat_side": int(base_mat_idx),
            "mat_bot": int(base_mat_idx),
            "is_base": True,
        })

    for idx_r, reg in enumerate(regions or ()):
        if not isinstance(reg, dict):
            continue
        m_def = int(reg.get("mat_idx", reg.get("mat_top", 0)))
        m_top = int(reg.get("mat_top", m_def))
        m_side = int(reg.get("mat_side", m_top))
        m_bot = int(reg.get("mat_bot", m_def))
        exp = float(reg.get("expand", 0.0))

        if "slope_axis" in reg and "bounds" in reg:
            b = reg["bounds"]
            ramp_regions.append({
                "x0": min(float(b[0]), float(b[1])) - exp,
                "x1": max(float(b[0]), float(b[1])) + exp,
                "y0": min(float(b[2]), float(b[3])) - exp,
                "y1": max(float(b[2]), float(b[3])) + exp,
                "slope_axis": str(reg["slope_axis"]),
                "z_start": float(reg.get("z_start", base_z_top)),
                "z_end": float(reg.get("z_end", reg.get("z_top", base_z_top))),
                "z_bot": reg.get("z_bot"),
                "mat_top": m_top,
                "mat_side": m_side,
                "mat_bot": m_bot,
            })
        elif "bounds" in reg:
            b = reg["bounds"]
            rect_regions.append({
                "x0": min(float(b[0]), float(b[1])) - exp,
                "x1": max(float(b[0]), float(b[1])) + exp,
                "y0": min(float(b[2]), float(b[3])) - exp,
                "y1": max(float(b[2]), float(b[3])) + exp,
                "z_top": float(reg.get("z_top", base_z_top)),
                "mat_top": m_top,
                "mat_side": m_side,
                "mat_bot": m_bot,
                "is_base": False,
                "order": idx_r,
            })
        else:
            poly = reg.get("footprint", reg.get("polygon", reg.get("points")))
            if poly is not None:
                poly_regions.append({
                    "poly": poly,
                    "z_top": float(reg.get("z_top", base_z_top)),
                    "z_bot": reg.get("z_bot"),
                    "thickness": float(reg.get("thickness", base_thickness)),
                    "expand": exp,
                    "mat_top": m_top,
                    "mat_side": m_side,
                    "mat_bot": m_bot,
                })

    # 1. Auto-snap accidental narrow seam gaps (`0 < gap <= seam_snap_tol`) between adjacent flat rectangular regions
    snapped_seams = 0
    snap_tol = max(0.0, float(seam_snap_tol))
    non_base_rects = [r for r in rect_regions if not r.get("is_base")]
    if snap_tol > 1e-6 and len(non_base_rects) >= 2:
        for i in range(len(non_base_rects)):
            ra = non_base_rects[i]
            for j in range(i + 1, len(non_base_rects)):
                rb = non_base_rects[j]
                # Check Y-overlapping X seam gap
                y_ov = min(ra["y1"], rb["y1"]) - max(ra["y0"], rb["y0"])
                if y_ov > 0.02:
                    g_ab = rb["x0"] - ra["x1"]
                    if 1e-5 < g_ab <= snap_tol:
                        mid = 0.5 * (ra["x1"] + rb["x0"])
                        ra["x1"] = mid
                        rb["x0"] = mid
                        snapped_seams += 1
                    g_ba = ra["x0"] - rb["x1"]
                    if 1e-5 < g_ba <= snap_tol:
                        mid = 0.5 * (rb["x1"] + ra["x0"])
                        rb["x1"] = mid
                        ra["x0"] = mid
                        snapped_seams += 1
                # Check X-overlapping Y seam gap
                x_ov = min(ra["x1"], rb["x1"]) - max(ra["x0"], rb["x0"])
                if x_ov > 0.02:
                    g_ab = rb["y0"] - ra["y1"]
                    if 1e-5 < g_ab <= snap_tol:
                        mid = 0.5 * (ra["y1"] + rb["y0"])
                        ra["y1"] = mid
                        rb["y0"] = mid
                        snapped_seams += 1
                    g_ba = ra["y0"] - rb["y1"]
                    if 1e-5 < g_ba <= snap_tol:
                        mid = 0.5 * (rb["y1"] + ra["y0"])
                        rb["y1"] = mid
                        ra["y0"] = mid
                        snapped_seams += 1

    all_z_tops = [float(base_z_top)] + [r["z_top"] for r in rect_regions] + [r["z_top"] for r in poly_regions]
    for rp in ramp_regions:
        all_z_tops.extend((rp["z_start"], rp["z_end"]))
    z_min_slab = (
        float(base_z_bot)
        if base_z_bot is not None
        else (min(all_z_tops) - max(0.02, float(base_thickness)))
    )

    # 2. Emit continuous base_polygon if supplied
    if base_polygon is not None:
        add_site_pavement_slab(
            bm_target,
            base_polygon,
            float(base_z_top),
            z_bot=z_min_slab,
            mat_top=int(base_mat_idx),
            mat_bot=int(base_mat_idx),
            mat_side=int(base_mat_idx),
        )

    # 3. Emit ALL flat rectangular regions (+ base_bounds) as ONE monolithic pure-quad shared-vertex solid!
    if rect_regions:
        xs = _dedupe_sorted_ticks([v for r in rect_regions for v in (r["x0"], r["x1"])], tol=1e-4)
        ys = _dedupe_sorted_ticks([v for r in rect_regions for v in (r["y0"], r["y1"])], tol=1e-4)
        zs = _dedupe_sorted_ticks([z_min_slab] + [r["z_top"] for r in rect_regions], tol=1e-4)
        nx, ny, nz = len(xs) - 1, len(ys) - 1, len(zs) - 1

        cell_mat: dict[tuple[int, int, int], int] = {}
        col_region: dict[tuple[int, int], dict[str, Any]] = {}
        for ix in range(nx):
            xc = 0.5 * (xs[ix] + xs[ix + 1])
            for iy in range(ny):
                yc = 0.5 * (ys[iy] + ys[iy + 1])
                win_r: dict[str, Any] | None = None
                for r in rect_regions:
                    if r["x0"] <= xc <= r["x1"] and r["y0"] <= yc <= r["y1"]:
                        if win_r is None or r["z_top"] >= win_r["z_top"] - 1e-6:
                            win_r = r
                if win_r is None:
                    continue
                col_region[(ix, iy)] = win_r
                z_cap = win_r["z_top"]
                for iz in range(nz):
                    if zs[iz + 1] <= z_cap + 1e-5:
                        cell_mat[(ix, iy, iz)] = win_r["mat_top"]

        def _pave_mat_map(ix: int, iy: int, iz: int, fdir: str, base_m: int) -> int:
            r = col_region.get((ix, iy))
            if r is None:
                return base_m
            if fdir == "+Z":
                return r["mat_top"]
            if fdir == "-Z":
                return r["mat_bot"]
            return r["mat_side"]

        _emit_cell_grid_bmesh(bm_target, xs, ys, zs, cell_mat, mat_map=_pave_mat_map, clean_coplanar_loops=True)

    # 4. Emit polygonal / curved slabs (stepped underside -> zero coplanar ZF!)
    emb = max(0.010, float(subbase_embed))
    for k_p, pr in enumerate(poly_regions):
        zb_p = (
            float(pr["z_bot"])
            if pr["z_bot"] is not None
            else (min(float(base_z_top), pr["z_top"]) - emb - 0.003 * (k_p + 1))
        )
        add_site_pavement_slab(
            bm_target,
            pr["poly"],
            pr["z_top"],
            z_bot=zb_p,
            expand=pr["expand"],
            mat_top=pr["mat_top"],
            mat_side=pr["mat_side"],
            mat_bot=pr["mat_bot"],
        )

    # 5. Emit sloped driveway/apron ramps
    for k_r, rp in enumerate(ramp_regions):
        zb_r = (
            float(rp["z_bot"])
            if rp["z_bot"] is not None
            else (min(rp["z_start"], rp["z_end"], float(base_z_top)) - emb - 0.003 * (k_r + 1))
        )
        _add_sloped_pavement_ramp_bmesh(
            bm_target,
            rp["x0"], rp["x1"], rp["y0"], rp["y1"],
            zb_r,
            rp["slope_axis"],
            rp["z_start"],
            rp["z_end"],
            mat_top=rp["mat_top"],
            mat_side=rp["mat_side"],
            mat_bot=rp["mat_bot"],
        )

    if rect_regions and (poly_regions or ramp_regions):
        weld_t_junctions_bmesh(bm_target, tol=1e-4)

    quadflow.ensure_all_islands_outward(bm_target)

    summary = {
        "region_count": len(regions or ()),
        "rect_regions": len(rect_regions),
        "poly_regions": len(poly_regions),
        "ramp_regions": len(ramp_regions),
        "snapped_seams": snapped_seams,
        "has_base": bool(base_bounds is not None or base_polygon is not None),
        "base_z_top": float(base_z_top),
    }

    if bm is not None:
        return summary

    if col is None:
        bm_target.free()
        raise ValueError("build_watertight_pavement_regions requires either `col` or `bm`.")

    ob = quadflow.finalize_part(
        bm_target,
        name,
        col,
        mats=list(mats) if mats else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        triangulate=False,
        triangulate_ngons_only=True,
        weld_tol=0.0,
    )
    ob["vf_arch_role"] = "site_ground"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_ground_z"] = float(base_z_top)
    ob["vf_pavement_region_count"] = int(len(regions or ()))
    ob["vf_pavement_snapped_seams"] = int(snapped_seams)
    return ob


# ---------------------------------------------------------------------------
# v3.1 Curved/Stepped Parapets, Swept Canopies/Marquees & Fluted Columns
# ---------------------------------------------------------------------------

def _resolve_arch_path_2d(
    path_pts: Footprint2D | Sequence[Any],
    *,
    closed_path: bool | None = None,
) -> tuple[list[tuple[float, float]], bool, bool]:
    """Normalize a `Footprint2D` or 2D/3D point sequence to `(pts_2d, closed, is_ccw)`."""
    if isinstance(path_pts, Footprint2D):
        c_flag = path_pts.closed if closed_path is None else bool(closed_path)
        return list(path_pts.points), c_flag, bool(path_pts.is_ccw)
    pts2 = _dedupe_2d([(float(p[0]), float(p[1])) for p in path_pts], closed=bool(closed_path))
    c_flag = False if closed_path is None else bool(closed_path)
    is_ccw = (_signed_area_2d(pts2) >= 0.0) if (c_flag and len(pts2) >= 3) else True
    return pts2, c_flag, is_ccw


def _path_miter_frames_2d(
    pts_2d: Sequence[tuple[float, float]],
    *,
    closed: bool,
    is_ccw: bool,
    miter_limit: float = 4.0,
) -> tuple[list[Vector], list[float], list[float]]:
    """Return `(miter_dirs, miter_scales, s_coords)` along a 2D polyline (outward normal per vertex)."""
    n = len(pts_2d)
    if n < 2:
        return [], [], [0.0]
    edge_count = n if closed else (n - 1)
    edge_norms = [
        _edge_outward_normal_2d(pts_2d[i], pts_2d[(i + 1) % n], ccw=is_ccw)
        for i in range(edge_count)
    ]
    min_dot = 1.0 / max(1.0, float(miter_limit))
    m_dirs: list[Vector] = []
    m_scales: list[float] = []
    for i in range(n):
        if not closed and i == 0:
            m_dirs.append(edge_norms[0].copy())
            m_scales.append(1.0)
        elif not closed and i == n - 1:
            m_dirs.append(edge_norms[-1].copy())
            m_scales.append(1.0)
        else:
            np_e = edge_norms[(i - 1) % edge_count]
            nn_e = edge_norms[i % edge_count]
            bis = np_e + nn_e
            if bis.length < 1e-6:
                m_dirs.append(nn_e.copy())
                m_scales.append(1.0)
            else:
                m2 = bis.normalized()
                m_dirs.append(m2)
                m_scales.append(1.0 / max(float(m2.dot(np_e)), min_dot))
    s_coords = [0.0]
    for i in range(1, n):
        s_coords.append(s_coords[-1] + math.hypot(pts_2d[i][0] - pts_2d[i - 1][0], pts_2d[i][1] - pts_2d[i - 1][1]))
    if closed:
        s_coords.append(s_coords[-1] + math.hypot(pts_2d[0][0] - pts_2d[-1][0], pts_2d[0][1] - pts_2d[-1][1]))
    return m_dirs, m_scales, s_coords


def _resolve_arch_mat_list(
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None,
    keys: Sequence[str],
) -> tuple[list[bpy.types.Material] | None, list[int]]:
    """Normalize material dict/sequence/single into `(mat_list, slot_indices)` matching `keys`."""
    if mats is None:
        return None, [0] * len(keys)
    if isinstance(mats, dict):
        chosen: list[bpy.types.Material] = []
        idxs: list[int] = []
        fallback = next((v for v in mats.values() if v is not None), None)
        for k in keys:
            m = mats.get(k) or fallback
            if m is None:
                idxs.append(0)
            else:
                if m not in chosen:
                    chosen.append(m)
                idxs.append(chosen.index(m))
        return (chosen or None), idxs
    if isinstance(mats, (list, tuple)):
        clean = [m for m in mats if m is not None]
        if not clean:
            return None, [0] * len(keys)
        return clean, [min(i, len(clean) - 1) for i in range(len(keys))]
    return [mats], [0] * len(keys)


def add_curved_parapet_facade_bmesh(
    bm: bmesh.types.BMesh,
    path_pts: Footprint2D | Sequence[Any],
    *,
    z_bot: float = 3.80,
    z_top: float = 6.20,
    thickness: float = 0.28,
    wall_embed: float = 0.008,
    z_top_fn: Callable[[float], float] | None = None,
    stepped_crown: Sequence[tuple[float, float, float]] | None = None,
    pergola_bays: int = 0,
    pergola_pier_w: float = 0.42,
    pergola_beam_h: float = 0.38,
    pergola_z_sill: float | None = None,
    cornice_proj: float = 0.0,
    cornice_h: float = 0.14,
    top_bevel: float = 0.014,
    closed_path: bool | None = None,
    miter_limit: float = 4.0,
    mat_main: int = 0,
    mat_trim: int = 1,
    mat_top: int | None = None,
    max_quad_aspect: float = 7.5,
) -> dict[str, Any]:
    """Build ONE monolithic pure-quad curved, angled, stepped, or open-bay Art Deco / modern parapet facade.

    Replaces voxelized `_emit_cell_grid_bmesh` hacks on curved sails, angled pergola parapets, and
    stepped commercial crowns with true boundary-exact single-island quad-flow topology:
      - Follows ANY straight, angled, chamfered, or curved `Footprint2D` / 2D polyline seamlessly.
      - Supports continuous curved crowns (`z_top_fn(u)`), stepped Art Deco ziggurat crowns
        (`stepped_crown=[(u0, u1, z_h), ...]`), projecting top cornice bands (`cornice_proj > 0`),
        and open-bay roof pergola frames (`pergola_bays >= 1`, monolithic piers + header beam).
      - Embeds `wall_embed` cleanly below `z_bot` (`0.000 mm` seam gap, `0` loose islands, `0` slivers!).
    """
    pts_raw, c_path, is_ccw = _resolve_arch_path_2d(path_pts, closed_path=closed_path)
    if len(pts_raw) < 2:
        return {"faces": 0, "pergola_bays": 0}

    fp_base = Footprint2D(pts_raw, closed=c_path, is_ccw=is_ccw)
    total_l = fp_base.total_length
    if total_l < 1e-4:
        return {"faces": 0, "pergola_bays": 0}

    th = max(0.06, float(thickness))
    z_lo = float(z_bot) - max(0.0, float(wall_embed))
    z_hi_base = max(z_lo + 0.12, float(z_top))
    m_top = int(mat_trim if mat_top is None else mat_top)
    n_bays = max(0, int(pergola_bays))

    raw_s: list[float] = list(fp_base.s_coords)
    if stepped_crown:
        for u0, u1, _zh in stepped_crown:
            raw_s.extend((max(0.0, min(1.0, float(u0))) * total_l, max(0.0, min(1.0, float(u1))) * total_l))

    pier_intervals: list[tuple[float, float]] = []
    if n_bays >= 1:
        pw = min(max(0.16, float(pergola_pier_w)), total_l / max(2.0, n_bays * 2.2))
        n_piers = n_bays if c_path else (n_bays + 1)
        if c_path:
            bay_pitch = total_l / n_bays
            for bi in range(n_piers):
                sa = bi * bay_pitch
                sb = min(total_l, sa + pw)
                pier_intervals.append((sa, sb))
                raw_s.extend((sa, sb))
        else:
            clear_tot = max(0.20, total_l - n_piers * pw)
            bay_w = clear_tot / n_bays
            cur_s = 0.0
            for bi in range(n_piers):
                sa = cur_s
                sb = min(total_l, sa + pw)
                pier_intervals.append((sa, sb))
                raw_s.extend((sa, sb))
                cur_s = sb + bay_w

    raw_s.sort()
    s_clean: list[float] = []
    for sv in raw_s:
        sc_v = max(0.0, min(total_l, float(sv)))
        if not s_clean or (sc_v - s_clean[-1]) > 1e-4:
            s_clean.append(sc_v)
    if abs(s_clean[-1] - total_l) > 1e-4:
        s_clean.append(total_l)

    max_s_step = max(1.25, min(2.40, (z_hi_base - z_lo) * 1.15))
    s_breaks: list[float] = [s_clean[0]]
    for i in range(len(s_clean) - 1):
        sa, sb = s_clean[i], s_clean[i + 1]
        steps = max(1, int(math.ceil((sb - sa) / max_s_step)))
        for k in range(1, steps + 1):
            s_breaks.append(sa + (sb - sa) * (k / steps))

    n_cols = len(s_breaks) - 1
    if n_cols < 1:
        return {"faces": 0, "pergola_bays": 0}
    n_s_verts = n_cols if c_path else (n_cols + 1)

    pts_sampled: list[tuple[float, float]] = []
    for j in range(n_s_verts):
        p_j, _, _ = fp_base.sample_at_s(s_breaks[j])
        pts_sampled.append((float(p_j.x), float(p_j.y)))
    m_dirs, m_scales, _ = _path_miter_frames_2d(pts_sampled, closed=c_path, is_ccw=is_ccw, miter_limit=miter_limit)

    def _pt_at(j: int, d_out: float) -> Vector:
        jj = (j % n_cols) if c_path else j
        px, py = pts_sampled[jj]
        mv = m_dirs[jj]
        ms = m_scales[jj]
        return Vector((px + mv.x * d_out * ms, py + mv.y * d_out * ms, 0.0))

    bm_local = bmesh.new()

    if n_bays >= 1:
        bh = min(max(0.14, float(pergola_beam_h)), (z_hi_base - z_lo) * 0.55)
        z_beam_bot = z_hi_base - bh
        z_sill_eff = float(pergola_z_sill) if pergola_z_sill is not None else z_lo
        z_sill_eff = max(z_lo, min(z_beam_bot - 0.16, z_sill_eff))
        z_list = [z_lo]
        if z_sill_eff > z_lo + 0.04:
            z_list.append(z_sill_eff)
        z_list.extend((z_beam_bot, z_hi_base))
        z_ticks = _dedupe_sorted_ticks(z_list, tol=1e-4)
        n_rows = len(z_ticks) - 1

        solid = [[False] * n_rows for _ in range(n_cols)]
        for j in range(n_cols):
            s_mid = 0.5 * (s_breaks[j] + s_breaks[j + 1])
            in_pier = any(sa - 1e-4 <= s_mid <= sb + 1e-4 for sa, sb in pier_intervals)
            for k in range(n_rows):
                z_mid = 0.5 * (z_ticks[k] + z_ticks[k + 1])
                if z_mid >= z_beam_bot - 1e-5 or z_mid <= z_sill_eff + 1e-5 or in_pier:
                    solid[j][k] = True

        v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

        def _gv(side: int, j_idx: int, k_idx: int) -> bmesh.types.BMVert:
            jj = (j_idx % n_cols) if c_path else j_idx
            key = (side, jj, k_idx)
            v = v_cache.get(key)
            if v is None:
                p2 = _pt_at(jj, 0.0 if side == 0 else -th)
                v = bm_local.verts.new((p2.x, p2.y, z_ticks[k_idx]))
                v_cache[key] = v
            return v

        def _eq(vs, mi: int) -> None:
            try:
                f = bm_local.faces.new(vs)
                f.material_index = mi
            except ValueError:
                pass

        for j in range(n_cols):
            jn = (j + 1) % n_cols if c_path else (j + 1)
            jp = (j - 1) % n_cols if c_path else (j - 1)
            for k in range(n_rows):
                if not solid[j][k]:
                    continue
                is_beam = z_ticks[k] >= z_beam_bot - 1e-5
                mi_face = int(mat_trim if is_beam else mat_main)
                _eq((_gv(0, j, k), _gv(0, jn, k), _gv(0, jn, k + 1), _gv(0, j, k + 1)), mi_face)
                _eq((_gv(1, jn, k), _gv(1, j, k), _gv(1, j, k + 1), _gv(1, jn, k + 1)), mi_face)
                if k == 0 or not solid[j][k - 1]:
                    _eq((_gv(1, j, k), _gv(1, jn, k), _gv(0, jn, k), _gv(0, j, k)), mi_face)
                if k == n_rows - 1 or not solid[j][k + 1]:
                    _eq((_gv(0, j, k + 1), _gv(0, jn, k + 1), _gv(1, jn, k + 1), _gv(1, j, k + 1)), m_top if k == n_rows - 1 else mi_face)
                if (not c_path and j == 0) or (jp >= 0 and not solid[jp][k]):
                    _eq((_gv(1, j, k), _gv(0, j, k), _gv(0, j, k + 1), _gv(1, j, k + 1)), mi_face)
                if (not c_path and j == n_cols - 1) or (jn < n_cols and not solid[jn][k]):
                    _eq((_gv(0, jn, k), _gv(1, jn, k), _gv(1, jn, k + 1), _gv(0, jn, k + 1)), mi_face)
    else:
        def _eval_z_top(s_val: float) -> float:
            u = max(0.0, min(1.0, s_val / total_l))
            if stepped_crown:
                for u0, u1, zh in stepped_crown:
                    if float(u0) - 1e-5 <= u <= float(u1) + 1e-5:
                        return max(z_lo + 0.14, float(zh))
            if z_top_fn is not None:
                return max(z_lo + 0.14, float(z_top_fn(u)))
            return z_hi_base

        c_proj = max(0.0, float(cornice_proj))
        c_h = max(0.04, float(cornice_h)) if c_proj > 1e-4 else 0.0
        t_bev = min(max(0.0, float(top_bevel)), th * 0.28, 0.030)

        if stepped_crown:
            col_zt = [_eval_z_top(0.5 * (s_breaks[j] + s_breaks[j + 1])) for j in range(n_cols)]
            z_all = sorted({round(z_lo, 5)} | {round(z, 5) for z in col_zt})
            z_ticks = _dedupe_sorted_ticks(z_all, tol=1e-4)
            n_rows = len(z_ticks) - 1
            solid = [[(z_ticks[k + 1] <= col_zt[j] + 1e-4) for k in range(n_rows)] for j in range(n_cols)]
            v_cache = {}

            def _gv_s(side: int, j_idx: int, k_idx: int) -> bmesh.types.BMVert:
                jj = (j_idx % n_cols) if c_path else j_idx
                key = (side, jj, k_idx)
                v = v_cache.get(key)
                if v is None:
                    p2 = _pt_at(jj, 0.0 if side == 0 else -th)
                    v = bm_local.verts.new((p2.x, p2.y, z_ticks[k_idx]))
                    v_cache[key] = v
                return v

            def _eq_s(vs, mi: int) -> None:
                try:
                    f = bm_local.faces.new(vs)
                    f.material_index = mi
                except ValueError:
                    pass

            for j in range(n_cols):
                jn = (j + 1) % n_cols if c_path else (j + 1)
                jp = (j - 1) % n_cols if c_path else (j - 1)
                for k in range(n_rows):
                    if not solid[j][k]:
                        continue
                    is_top_band = (k == n_rows - 1) or (not solid[j][k + 1])
                    mi_f = int(mat_main)
                    _eq_s((_gv_s(0, j, k), _gv_s(0, jn, k), _gv_s(0, jn, k + 1), _gv_s(0, j, k + 1)), mi_f)
                    _eq_s((_gv_s(1, jn, k), _gv_s(1, j, k), _gv_s(1, j, k + 1), _gv_s(1, jn, k + 1)), mi_f)
                    if k == 0:
                        _eq_s((_gv_s(1, j, k), _gv_s(1, jn, k), _gv_s(0, jn, k), _gv_s(0, j, k)), mi_f)
                    if is_top_band:
                        _eq_s((_gv_s(0, j, k + 1), _gv_s(0, jn, k + 1), _gv_s(1, jn, k + 1), _gv_s(1, j, k + 1)), m_top)
                    if (not c_path and j == 0) or (jp >= 0 and not solid[jp][k]):
                        _eq_s((_gv_s(1, j, k), _gv_s(0, j, k), _gv_s(0, j, k + 1), _gv_s(1, j, k + 1)), int(mat_trim))
                    if (not c_path and j == n_cols - 1) or (jn < n_cols and not solid[jn][k]):
                        _eq_s((_gv_s(0, jn, k), _gv_s(1, jn, k), _gv_s(1, jn, k + 1), _gv_s(0, jn, k + 1)), int(mat_trim))
        else:
            rings: list[list[bmesh.types.BMVert]] = []
            prof_mats: list[int] = []
            has_cornice = c_proj > 1e-4
            has_bevel = (not has_cornice) and (t_bev > 1e-4)
            for j in range(n_s_verts):
                zt_j = _eval_z_top(s_breaks[j])
                if has_cornice:
                    z_cb = max(z_lo + 0.08, zt_j - c_h)
                    z_cm = min(zt_j - t_bev - 0.005, z_cb + 0.025)
                    # Matched back-wall cornice-band tick `(-th, z_cb)` cleanly separates shaft (`mat_main`)
                    # from cornice (`mat_trim`) AND yields 100% crisp 3-quad + 1-tri open-end caps!
                    prof_j = [
                        (-th, z_lo),
                        (0.0, z_lo),
                        (0.0, z_cb),
                        (c_proj, z_cm),
                        (c_proj, zt_j - t_bev),
                        (c_proj - t_bev, zt_j),
                        (-th + t_bev, zt_j),
                        (-th, zt_j - t_bev),
                        (-th, z_cb),
                    ]
                    if not prof_mats:
                        prof_mats = [
                            int(mat_main), int(mat_main), int(mat_trim), int(mat_trim),
                            int(mat_trim), m_top, int(mat_trim), int(mat_trim), int(mat_main),
                        ]
                elif has_bevel:
                    prof_j = [
                        (-th, z_lo),
                        (0.0, z_lo),
                        (0.0, zt_j - t_bev),
                        (-t_bev, zt_j),
                        (-th + t_bev, zt_j),
                        (-th, zt_j - t_bev),
                    ]
                    if not prof_mats:
                        prof_mats = [int(mat_main), int(mat_main), int(mat_trim), m_top, int(mat_trim), int(mat_main)]
                else:
                    prof_j = [(-th, z_lo), (0.0, z_lo), (0.0, zt_j), (-th, zt_j)]
                    if not prof_mats:
                        prof_mats = [int(mat_main), int(mat_main), m_top, int(mat_main)]

                rg: list[bmesh.types.BMVert] = []
                for d_o, zz in prof_j:
                    p2 = _pt_at(j, d_o)
                    rg.append(bm_local.verts.new((p2.x, p2.y, zz)))
                rings.append(rg)

            n_p = len(rings[0])
            seg_lim = n_cols if c_path else (n_s_verts - 1)
            # Triangulate ONLY the single horizontal top crown band (`p == top_p`) when `z_top_fn` creates
            # a curved saddle twist -> 0.000 mm twist AND every vertex keeps <= 2 incident tris (0 starbursts!)
            top_p = 5 if has_cornice else (3 if has_bevel else 2)
            check_twist = z_top_fn is not None
            for j in range(seg_lim):
                jn = (j + 1) % n_s_verts
                r0, r1 = rings[j], rings[jn]
                for p in range(n_p):
                    pn = (p + 1) % n_p
                    vs4 = (r0[p], r1[p], r1[pn], r0[pn])
                    if check_twist and p == top_p:
                        c0, c1, c2, c3 = vs4[0].co, vs4[1].co, vs4[2].co, vs4[3].co
                        n_tri = (c1 - c0).cross(c2 - c0)
                        if n_tri.length > 1e-9:
                            twist_d = abs(float((c3 - c0).dot(n_tri.normalized())))
                            if twist_d > 5e-5:
                                if (j % 2) == 0:
                                    f_a = bm_local.faces.new((vs4[0], vs4[1], vs4[2]))
                                    f_b = bm_local.faces.new((vs4[0], vs4[2], vs4[3]))
                                else:
                                    f_a = bm_local.faces.new((vs4[0], vs4[1], vs4[3]))
                                    f_b = bm_local.faces.new((vs4[1], vs4[2], vs4[3]))
                                f_a.material_index = prof_mats[p]
                                f_b.material_index = prof_mats[p]
                                continue
                    f = bm_local.faces.new(vs4)
                    f.material_index = prof_mats[p]

            if not c_path:
                # 100% balanced analytical open-end caps (ZERO elongated 24x bevel strips, ZERO starbursts!)
                for end_idx, flip_c in ((0, True), (-1, False)):
                    rv = rings[end_idx]
                    j_ref = 0 if end_idx == 0 else (n_s_verts - 1)
                    zt_e = _eval_z_top(s_breaks[0 if end_idx == 0 else -1])
                    if has_cornice:
                        z_cb_e = max(z_lo + 0.08, zt_e - c_h)
                        # Place 2 interior crown-transition verts strictly inside cornice so top bevel
                        # NEVER forms a 24x skinny trapezoid across the full parapet+cornice width!
                        d_ins = min(0.055, max(0.032, t_bev * 3.0), (th + c_proj) * 0.24)
                        z_ins = max(z_cb_e + 0.025, zt_e - min(0.058, max(0.036, t_bev * 3.2), (zt_e - z_cb_e) * 0.45))
                        pl_2 = _pt_at(j_ref, -th + d_ins)
                        pr_2 = _pt_at(j_ref, c_proj - d_ins)
                        v_ml = bm_local.verts.new((pl_2.x, pl_2.y, z_ins))
                        v_mr = bm_local.verts.new((pr_2.x, pr_2.y, z_ins))
                        cap_polys = [
                            (rv[0], rv[1], rv[2], rv[8]),
                            (rv[8], rv[2], v_mr, v_ml),
                            (rv[2], rv[3], rv[4], v_mr),
                            (v_mr, rv[4], rv[5]),
                            (v_ml, v_mr, rv[5], rv[6]),
                            (rv[7], v_ml, rv[6]),
                            (rv[8], v_ml, rv[7]),
                        ]
                    elif has_bevel:
                        d_ins = min(0.050, max(0.028, t_bev * 2.8), th * 0.30)
                        z_ins = max(z_lo + 0.06, zt_e - d_ins)
                        pl_2 = _pt_at(j_ref, -th + d_ins)
                        pr_2 = _pt_at(j_ref, -d_ins)
                        v_ml = bm_local.verts.new((pl_2.x, pl_2.y, z_ins))
                        v_mr = bm_local.verts.new((pr_2.x, pr_2.y, z_ins))
                        cap_polys = [
                            (rv[0], rv[1], v_mr, v_ml),
                            (rv[1], rv[2], v_mr),
                            (v_mr, rv[2], rv[3]),
                            (v_ml, v_mr, rv[3], rv[4]),
                            (rv[5], v_ml, rv[4]),
                            (rv[0], v_ml, rv[5]),
                        ]
                    else:
                        cap_polys = [(rv[0], rv[1], rv[2], rv[3])]
                    for vs in cap_polys:
                        fc = bm_local.faces.new(tuple(reversed(vs)) if flip_c else vs)
                        fc.material_index = int(mat_trim)

    quadflow.ensure_all_islands_outward(bm_local)
    quadflow.subdivide_elongated_coplanar_quads(bm_local, max_quad_aspect=float(max_quad_aspect), uv_name="UVMap")
    quadflow._apply_uv_rect_to_faces(bm_local, list(bm_local.faces), "UVMap")
    n_out_faces = len(bm_local.faces)
    _copy_bmesh_into(bm_local, bm)
    bm_local.free()
    return {
        "faces": n_out_faces,
        "path_length": round(float(total_l), 4),
        "z_bot": round(float(z_lo), 4),
        "z_top": round(float(z_hi_base), 4),
        "pergola_bays": n_bays,
        "has_sloped_crown": bool(z_top_fn is not None and n_bays == 0 and not stepped_crown),
    }


def add_curved_parapet_facade(
    col: bpy.types.Collection,
    path_pts: Footprint2D | Sequence[Any],
    name: str = "Curved_Parapet_Facade",
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] | None = None,
    asset_set: str = "architecture_trim",
    sharp_angle: float = 35.0,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a finalized, QA-tagged monolithic curved/stepped parapet or Art Deco roof pergola object."""
    mat_list, m_idxs = _resolve_arch_mat_list(mats, ("main", "trim", "top"))
    bm = bmesh.new()
    info = add_curved_parapet_facade_bmesh(
        bm,
        path_pts,
        mat_main=kwargs.pop("mat_main", m_idxs[0]),
        mat_trim=kwargs.pop("mat_trim", m_idxs[1]),
        mat_top=kwargs.pop("mat_top", m_idxs[2]),
        **kwargs,
    )
    zone_meta: dict[int, str] = {}
    quadflow.tag_faces_zone(bm, list(bm.faces), "parapet_facade", zone_meta)
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=mat_list,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
        zone_meta=zone_meta,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    ob["vf_arch_role"] = "parapet_facade"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_nested_fit"] = True
    ob["vf_beveled_rim"] = True
    ob["vf_parapet_length"] = float(info.get("path_length", 0.0))
    if info.get("has_sloped_crown"):
        ob["vf_allow_sloped_datum"] = True
    return ob


def add_swept_canopy_marquee_bmesh(
    bm: bmesh.types.BMesh,
    path_pts: Footprint2D | Sequence[Any],
    *,
    z_bot: float = 3.50,
    height: float = 0.42,
    projection: float = 1.15,
    wall_embed: float = 0.024,
    profile_style: str = "bullnose",
    flute_count: int = 4,
    bullnose_segs: int | None = None,
    recess_depth: float = 0.035,
    closed_path: bool | None = None,
    miter_limit: float = 4.0,
    mat_fascia: int = 0,
    mat_soffit: int = 1,
    mat_roof: int = 2,
    mat_accent: int | None = None,
    detail_tier: str | dict[str, Any] | None = None,
    max_quad_aspect: float = 7.5,
) -> dict[str, Any]:
    """Sweep ONE monolithic watertight commercial canopy, curved bullnose marquee, or Art Deco eyebrow.

    Supports 4 zero-voxel architectural profiles along ANY straight, angled, chamfered, or curved path:
      - `"bullnose"`: Streamline Moderne smooth semicircular curved nose fascia + flat roof + soffit.
      - `"fluted_deco"`: Multi-rib horizontal fluted Art Deco eyebrow canopy (bold beveled horizontal ribs!).
      - `"eyebrow"`: Sleek cantilevered beveled slab eyebrow with subtle rain slope & underside drip reveal.
      - `"marquee"`: Deep storefront theater/retail marquee with beveled upper/lower trim & recessed sign band.

    All open-path end caps are built with `_cap_polygon_2d_clean` (ZERO ear-clip slivers, ZERO starbursts!)
    and embed `wall_embed` solidly into the host wall (`0.000 mm` seam gap, `0` loose islands).
    """
    pts_raw, c_path, is_ccw = _resolve_arch_path_2d(path_pts, closed_path=closed_path)
    if len(pts_raw) < 2:
        return {"faces": 0, "style": profile_style}

    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    h = max(0.14, float(height))
    proj = max(0.16, float(projection))
    ew = max(0.004, float(wall_embed))
    zb = float(z_bot)
    zt = zb + h
    style_low = str(profile_style or "bullnose").strip().lower()
    m_acc = int(mat_fascia if mat_accent is None else mat_accent)

    prof: list[tuple[float, float]] = []
    edge_mats: list[int] = []
    n_fl_used = 0
    if style_low == "fluted_deco":
        n_fl = max(2, min(6, int(flute_count)))
        n_fl_used = n_fl
        n_coves = n_fl - 1
        ch_h = (h * 0.36) / max(1, n_fl)
        rib_h = (h - n_coves * ch_h) / n_fl
        slope_h = min(0.012, ch_h * 0.24)
        taper_max = min(0.036, proj * 0.05)
        d_rib_min = proj - taper_max
        d_recess = max(0.06, d_rib_min - max(0.045, min(proj * 0.20, float(recess_depth) * 1.45)))
        prof.append((-ew, zb))
        edge_mats.append(int(mat_soffit))
        z_cur = zb
        for fi in range(n_fl):
            t_taper = fi / max(1, n_fl - 1)
            d_rib = proj - t_taper * taper_max
            z_top_r = zt if fi == n_fl - 1 else (z_cur + rib_h)
            prof.append((d_rib, z_cur))
            edge_mats.append(int(mat_fascia))
            prof.append((d_rib, z_top_r))
            if fi < n_fl - 1:
                edge_mats.append(int(m_acc))
                prof.append((d_recess, z_top_r + slope_h))
                edge_mats.append(int(m_acc))
                prof.append((d_recess, z_top_r + ch_h - slope_h))
                edge_mats.append(int(mat_fascia))
                z_cur = z_top_r + ch_h
            else:
                edge_mats.append(int(mat_roof))
        prof.append((-ew, zt))
        edge_mats.append(int(mat_soffit))
    elif style_low == "eyebrow":
        bev = min(0.028, h * 0.18, proj * 0.15)
        slope_drop = min(0.025, h * 0.12)
        prof = [
            (-ew, zb),
            (proj - bev, zb),
            (proj, zb + bev),
            (proj, zt - slope_drop - bev),
            (proj - bev, zt - slope_drop),
            (-ew, zt),
        ]
        edge_mats = [int(mat_soffit), int(mat_fascia), int(mat_fascia), int(mat_fascia), int(mat_roof), int(mat_soffit)]
    elif style_low == "marquee":
        lip_h = min(0.075, h * 0.20)
        bev = min(0.018, lip_h * 0.35)
        rec = min(max(0.018, float(recess_depth)), proj * 0.25)
        prof = [
            (-ew, zb),
            (proj - bev, zb),
            (proj, zb + bev),
            (proj, zb + lip_h),
            (proj - rec, zb + lip_h + bev),
            (proj - rec, zt - lip_h - bev),
            (proj, zt - lip_h),
            (proj, zt - bev),
            (proj - bev, zt),
            (-ew, zt),
        ]
        edge_mats = [
            int(mat_soffit), int(mat_fascia), int(mat_fascia), int(mat_fascia),
            int(m_acc), int(mat_fascia), int(mat_fascia), int(mat_fascia), int(mat_roof), int(mat_soffit),
        ]
    else:
        r_nose = min(0.5 * h, proj * 0.48)
        d_tan = proj - r_nose
        n_arc = int(bullnose_segs) if bullnose_segs is not None else max(6, int(math.ceil(tier.resolve_segs("tube") / 2.0)))
        n_arc = max(4, n_arc)
        if n_arc % 2 == 1:
            n_arc += 1
        prof.append((-ew, zb))
        edge_mats.append(int(mat_soffit))
        zc_nose = zb + 0.5 * h
        for k in range(n_arc + 1):
            ang = -0.5 * math.pi + math.pi * (k / n_arc)
            dk = d_tan + r_nose * math.cos(ang)
            zk = zc_nose + r_nose * math.sin(ang)
            prof.append((dk, zk))
            if k < n_arc:
                edge_mats.append(int(mat_fascia))
            else:
                edge_mats.append(int(mat_roof))
        prof.append((-ew, zt))
        edge_mats.append(int(mat_soffit))

    fp_base = Footprint2D(pts_raw, closed=c_path, is_ccw=is_ccw)
    max_s_step = max(1.10, min(2.20, proj * 1.85))
    s_breaks: list[float] = [fp_base.s_coords[0]]
    for i in range(len(fp_base.s_coords) - 1):
        sa, sb = fp_base.s_coords[i], fp_base.s_coords[i + 1]
        steps = max(1, int(math.ceil((sb - sa) / max_s_step)))
        for k in range(1, steps + 1):
            s_breaks.append(sa + (sb - sa) * (k / steps))
    n_cols = len(s_breaks) - 1
    n_s_verts = n_cols if c_path else (n_cols + 1)
    pts_path = []
    for j in range(n_s_verts):
        pj, _, _ = fp_base.sample_at_s(s_breaks[j])
        pts_path.append((float(pj.x), float(pj.y)))

    m_dirs, m_scales, arc_s = _path_miter_frames_2d(pts_path, closed=c_path, is_ccw=is_ccw, miter_limit=miter_limit)
    total_l = max(1e-5, arc_s[-1])

    bm_local = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    for j in range(n_s_verts):
        px, py = pts_path[j]
        mv = m_dirs[j]
        ms = m_scales[j]
        rings.append([
            bm_local.verts.new((px + mv.x * (d_o * ms), py + mv.y * (d_o * ms), z_p))
            for d_o, z_p in prof
        ])

    n_p = len(prof)
    prof_s = [0.0]
    for p in range(n_p):
        pn = (p + 1) % n_p
        prof_s.append(prof_s[-1] + math.hypot(prof[pn][0] - prof[p][0], prof[pn][1] - prof[p][1]))
    prof_perim = max(1e-5, prof_s[-1])

    uv_layer = bm_local.loops.layers.uv.new("UVMap")
    denom = max(total_l, prof_perim, 1e-4)
    u_span = 0.996 * (total_l / denom)
    v_span = 0.996 * (prof_perim / denom)

    seg_count = n_s_verts if c_path else (n_s_verts - 1)
    for j in range(seg_count):
        jn = (j + 1) % n_s_verts
        s0 = arc_s[j]
        s1 = total_l if (c_path and j == n_s_verts - 1) else arc_s[jn]
        u0 = 0.002 + u_span * (s0 / total_l)
        u1 = 0.002 + u_span * (s1 / total_l)
        for p in range(n_p):
            pn = (p + 1) % n_p
            v0 = 0.002 + v_span * (prof_s[p] / prof_perim)
            v1 = 0.002 + v_span * (prof_s[p + 1] / prof_perim)
            f = bm_local.faces.new((rings[j][p], rings[jn][p], rings[jn][pn], rings[j][pn]))
            f.material_index = edge_mats[p]
            for lp, uv_c in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_layer].uv = uv_c

    if not c_path:
        # Clean deterministic analytical end-caps per canopy style (ZERO micro-edges, ZERO starbursts!)
        def _c2(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
            return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

        def _add_q_or_2t(
            pts_l: list[tuple[float, float]], f_l: list[tuple[int, ...]], a: int, b: int, c: int, d: int
        ) -> None:
            if all(_c2(pts_l[x], pts_l[y], pts_l[z]) > 1e-10 for x, y, z in ((a, b, c), (b, c, d), (c, d, a), (d, a, b))):
                f_l.append((a, b, c, d))
            elif _c2(pts_l[a], pts_l[b], pts_l[c]) > 1e-10 and _c2(pts_l[a], pts_l[c], pts_l[d]) > 1e-10:
                f_l.append((a, b, c))
                f_l.append((a, c, d))
            else:
                f_l.append((a, b, d))
                f_l.append((b, c, d))

        cap_pts = list(prof)
        cap_faces: list[tuple[int, ...]] = []
        ew_x = prof[0][0]
        p_tl = len(prof) - 1

        if style_low == "eyebrow":
            dx_n = min(0.10, max(0.055, (prof[2][0] - prof[1][0]) * 2.6))
            dz_n = min(0.28 * h, dx_n)
            sb = len(cap_pts); cap_pts.append((prof[2][0] - dx_n, zb + dz_n))
            st = len(cap_pts); cap_pts.append((prof[2][0] - dx_n, prof[4][1] - dz_n))
            cm = len(cap_pts); cap_pts.append((ew_x + 0.36 * (prof[2][0] - dx_n - ew_x), zb + 0.5 * h))
            cap_faces.extend([
                (1, 2, sb), (sb, 2, 3, st), (st, 3, 4),
                (0, 1, sb, cm), (cm, sb, st), (cm, st, 4, 5), (0, cm, 5),
            ])
        elif style_low == "marquee":
            x_rec = prof[4][0]
            dx_n = min(0.09, max(0.055, (prof[2][0] - x_rec) * 1.9))
            sb = len(cap_pts); cap_pts.append((x_rec - dx_n, 0.5 * (zb + prof[4][1])))
            st = len(cap_pts); cap_pts.append((x_rec - dx_n, 0.5 * (zt + prof[5][1])))
            cm = len(cap_pts); cap_pts.append((ew_x + 0.36 * (x_rec - dx_n - ew_x), zb + 0.5 * h))
            lb = len(cap_pts); cap_pts.append((x_rec + 0.35 * (prof[2][0] - x_rec), 0.5 * (prof[2][1] + prof[3][1])))
            lt = len(cap_pts); cap_pts.append((x_rec + 0.35 * (prof[2][0] - x_rec), 0.5 * (prof[6][1] + prof[7][1])))
            cap_faces.extend([
                (1, 2, lb), (2, 3, lb), (3, 4, lb), (1, lb, sb), (lb, 4, sb),
                (sb, 4, 5, st),
                (5, 6, lt), (6, 7, lt), (7, 8, lt), (st, 5, lt), (st, lt, 8),
                (0, 1, sb, cm), (cm, sb, st), (cm, st, 8, 9), (0, cm, 9),
            ])
        elif style_low == "fluted_deco" and n_fl_used >= 2:
            d_rec_c = prof[3][0]
            tr0 = 1 + 4 * (n_fl_used - 1)
            tr1 = 2 + 4 * (n_fl_used - 1)
            last_c1 = 4 * (n_fl_used - 1)
            pitch_c = h / n_fl_used
            x1 = max(ew_x + 0.20, d_rec_c - min(0.062, max(0.038, 0.55 * pitch_c)))
            coves: list[int] = []
            for fi in range(n_fl_used - 1):
                ic0, ic1 = 3 + 4 * fi, 4 + 4 * fi
                coves.append(len(cap_pts))
                cap_pts.append((x1, 0.5 * (cap_pts[ic0][1] + cap_pts[ic1][1])))
            cap_faces.append((1, 2, 3))
            cap_faces.append((1, 3, coves[0]))
            for fi in range(n_fl_used - 1):
                ic0, ic1 = 3 + 4 * fi, 4 + 4 * fi
                cap_faces.append((coves[fi], ic0, ic1))
                if fi < n_fl_used - 2:
                    r0_i, r1_i, nc0_i = 1 + 4 * (fi + 1), 2 + 4 * (fi + 1), 3 + 4 * (fi + 1)
                    cap_faces.append((ic1, r0_i, r1_i, nc0_i))
                    cap_faces.append((coves[fi], ic1, nc0_i, coves[fi + 1]))
            cap_faces.append((last_c1, tr0, tr1))
            cap_faces.append((coves[-1], last_c1, tr1))
            if len(coves) == 1:
                cm = len(cap_pts); cap_pts.append((ew_x + 0.44 * (x1 - ew_x), zb + 0.5 * h))
                cap_faces.extend([(0, 1, coves[0], cm), (cm, coves[0], tr1, p_tl), (0, cm, p_tl)])
            else:
                x2 = ew_x + 0.44 * (x1 - ew_x)
                z_sb = max(cap_pts[coves[0]][1] + 0.02, zb + 0.32 * h)
                z_st = min(cap_pts[coves[-1]][1] - 0.02, zt - 0.32 * h)
                if z_st <= z_sb + 0.05:
                    z_sb = zb + 0.36 * h
                    z_st = zt - 0.36 * h
                s_b = len(cap_pts); cap_pts.append((x2, z_sb))
                s_t = len(cap_pts); cap_pts.append((x2, z_st))
                mid_k = len(coves) // 2
                for k_c in range(mid_k):
                    cap_faces.append((s_b, coves[k_c], coves[k_c + 1]))
                cap_faces.append((s_b, coves[mid_k], s_t))
                for k_c in range(mid_k, len(coves) - 1):
                    cap_faces.append((s_t, coves[k_c], coves[k_c + 1]))
                _add_q_or_2t(cap_pts, cap_faces, 0, 1, coves[0], s_b)
                _add_q_or_2t(cap_pts, cap_faces, s_t, coves[-1], tr1, p_tl)
                cap_faces.append((0, s_b, s_t, p_tl))
        else:
            # Bullnose semicircular cap (proven 0-sliver across n_arc = 4, 6, 8, 10, 12, 16!)
            r_b = 0.5 * h
            zc_b = zb + r_b
            d_tan_b = prof[1][0]
            n_arc_b = len(prof) - 3
            if n_arc_b <= 4:
                cn = len(cap_pts); cap_pts.append((d_tan_b + 0.12 * r_b, zc_b))
                for k_a in range(n_arc_b):
                    cap_faces.append((cn, 1 + k_a, 2 + k_a))
                cm = len(cap_pts); cap_pts.append((ew_x + 0.42 * (d_tan_b - ew_x), zc_b))
                cap_faces.extend([(0, 1, cn, cm), (cm, cn, n_arc_b + 1, p_tl), (0, cm, p_tl)])
            else:
                m_h = n_arc_b // 2
                r_in = 0.52 * r_b
                inner_ids: list[int] = []
                for k_a in range(m_h + 1):
                    ang_k = -0.5 * math.pi + math.pi * (k_a / m_h)
                    inner_ids.append(len(cap_pts))
                    cap_pts.append((d_tan_b + r_in * math.cos(ang_k), zc_b + r_in * math.sin(ang_k)))
                for ki in range(m_h):
                    o0 = 1 + 2 * ki
                    o1 = o0 + 1
                    o2 = o0 + 2
                    if ki < m_h // 2:
                        cap_faces.append((inner_ids[ki], o0, o1))
                        cap_faces.append((inner_ids[ki], o1, o2, inner_ids[ki + 1]))
                    else:
                        cap_faces.append((inner_ids[ki], o0, o1, inner_ids[ki + 1]))
                        cap_faces.append((inner_ids[ki + 1], o1, o2))
                dx_tr = min(0.65 * r_b, max(0.28 * r_b, 0.35 * (d_tan_b - ew_x)))
                x_tr = d_tan_b - dx_tr
                b_l = len(cap_pts); cap_pts.append((x_tr, zc_b - 0.42 * r_b))
                t_l = len(cap_pts); cap_pts.append((x_tr, zc_b + 0.42 * r_b))
                if m_h <= 4:
                    c_in = len(cap_pts); cap_pts.append((d_tan_b + 0.04 * r_b, zc_b))
                    if m_h == 3:
                        cap_faces.append((c_in, inner_ids[0], inner_ids[1], inner_ids[2]))
                        cap_faces.append((c_in, inner_ids[2], inner_ids[3]))
                    else:
                        cap_faces.append((c_in, inner_ids[0], inner_ids[1], inner_ids[2]))
                        cap_faces.append((c_in, inner_ids[2], inner_ids[3], inner_ids[4]))
                    cap_faces.extend([(b_l, inner_ids[0], c_in), (b_l, c_in, t_l), (t_l, c_in, inner_ids[-1])])
                else:
                    c_b = len(cap_pts); cap_pts.append((d_tan_b + 0.08 * r_b, zc_b - 0.18 * r_b))
                    c_t = len(cap_pts); cap_pts.append((d_tan_b + 0.08 * r_b, zc_b + 0.18 * r_b))
                    mid_m = m_h // 2
                    for ki in range(mid_m):
                        cap_faces.append((c_b, inner_ids[ki], inner_ids[ki + 1]))
                    cap_faces.append((c_b, inner_ids[mid_m], c_t))
                    for ki in range(mid_m, m_h):
                        cap_faces.append((c_t, inner_ids[ki], inner_ids[ki + 1]))
                    cap_faces.extend([(b_l, inner_ids[0], c_b), (b_l, c_b, c_t, t_l), (t_l, c_t, inner_ids[-1])])
                if (x_tr - ew_x) > 0.75 * h:
                    cm = len(cap_pts); cap_pts.append((ew_x + 0.45 * (x_tr - ew_x), zc_b))
                    _add_q_or_2t(cap_pts, cap_faces, 0, 1, b_l, cm)
                    cap_faces.extend([(1, inner_ids[0], b_l), (cm, b_l, t_l)])
                    _add_q_or_2t(cap_pts, cap_faces, cm, t_l, n_arc_b + 1, p_tl)
                    cap_faces.extend([(t_l, inner_ids[-1], n_arc_b + 1), (0, cm, p_tl)])
                else:
                    cap_faces.extend([(0, 1, inner_ids[0], b_l), (t_l, inner_ids[-1], n_arc_b + 1, p_tl), (0, b_l, t_l, p_tl)])

        px_min = min(p[0] for p in cap_pts)
        py_min = min(p[1] for p in cap_pts)
        px_span = max(1e-5, max(p[0] for p in cap_pts) - px_min)
        py_span = max(1e-5, max(p[1] for p in cap_pts) - py_min)

        for end_idx, flip_c in ((0, True), (n_s_verts - 1, False)):
            ring_ord = list(rings[end_idx])
            px_e, py_e = pts_path[end_idx]
            mv_e = m_dirs[end_idx]
            ms_e = m_scales[end_idx]
            all_v = list(ring_ord)
            for k_i in range(len(ring_ord), len(cap_pts)):
                d_c, z_c = cap_pts[k_i]
                all_v.append(bm_local.verts.new((px_e + mv_e.x * (d_c * ms_e), py_e + mv_e.y * (d_c * ms_e), z_c)))
            for f_idxs in cap_faces:
                idxs_ord = tuple(reversed(f_idxs)) if flip_c else f_idxs
                fc = bm_local.faces.new([all_v[idx] for idx in idxs_ord])
                fc.material_index = int(mat_fascia)
                for lp, idx in zip(fc.loops, idxs_ord):
                    lp[uv_layer].uv = (
                        0.002 + 0.996 * (cap_pts[idx][0] - px_min) / px_span,
                        0.002 + 0.996 * (cap_pts[idx][1] - py_min) / py_span,
                    )

    quadflow.ensure_all_islands_outward(bm_local)
    quadflow.subdivide_elongated_coplanar_quads(bm_local, max_quad_aspect=float(max_quad_aspect), uv_name="UVMap")
    n_out_faces = len(bm_local.faces)
    _copy_bmesh_into(bm_local, bm)
    bm_local.free()
    return {
        "faces": n_out_faces,
        "style": style_low,
        "path_length": round(float(total_l), 4),
        "z_bot": round(zb, 4),
        "z_top": round(zt, 4),
        "projection": round(proj, 4),
    }


def add_swept_canopy_marquee(
    col: bpy.types.Collection,
    path_pts: Footprint2D | Sequence[Any],
    name: str = "Canopy_Marquee",
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] | None = None,
    asset_set: str = "architecture_trim",
    sharp_angle: float = 35.0,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a finalized, QA-tagged monolithic curved/angled canopy or Art Deco marquee object."""
    mat_list, m_idxs = _resolve_arch_mat_list(mats, ("fascia", "soffit", "roof", "accent"))
    bm = bmesh.new()
    info = add_swept_canopy_marquee_bmesh(
        bm,
        path_pts,
        mat_fascia=kwargs.pop("mat_fascia", m_idxs[0]),
        mat_soffit=kwargs.pop("mat_soffit", m_idxs[1]),
        mat_roof=kwargs.pop("mat_roof", m_idxs[2]),
        mat_accent=kwargs.pop("mat_accent", m_idxs[3]),
        detail_tier=detail_tier,
        **kwargs,
    )
    zone_meta: dict[int, str] = {}
    quadflow.tag_faces_zone(bm, list(bm.faces), "canopy_marquee", zone_meta)
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=mat_list,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
        zone_meta=zone_meta,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    ob["vf_arch_role"] = "canopy"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_nested_fit"] = True
    ob["vf_canopy_style"] = str(info.get("style", "bullnose"))
    return ob


def add_fluted_column_wrap_bmesh(
    bm: bmesh.types.BMesh,
    center_xy: tuple[float, float],
    *,
    z_bot: float = 0.0,
    z_top: float = 3.80,
    radius: float = 0.20,
    style: str = "fluted_round",
    flute_count: int = 12,
    flute_depth: float = 0.011,
    base_h: float = 0.24,
    base_proj: float = 0.042,
    capital_h: float = 0.20,
    capital_proj: float = 0.042,
    top_embed: float = 0.008,
    yaw_rad: float = 0.0,
    width_x: float | None = None,
    depth_y: float | None = None,
    mat_shaft: int = 0,
    mat_trim: int = 1,
    detail_tier: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ONE monolithic single-island fluted round column, modernist portico column, or stepped corner pier.

    Engineering guarantees:
      - 1 single closed watertight pure-quad manifold from `z_bot` (flush at ground) to `z_top + top_embed`
        (cleanly tucked into canopy/soffit with `0.000 mm` air gap).
      - Pole-free Coons quad top & bottom caps (`quadflow.cap_ring_coons_quad`, ZERO starburst fans!).
      - Tier-calibrated circumference (`N_eff >= min_n_eff`) across `low`/`standard`/`high`/`ultra`.
    """
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    cx, cy = float(center_xy[0]), float(center_xy[1])
    z0 = float(z_bot)
    z1 = max(z0 + 0.50, float(z_top))
    z_cap_top = z1 + max(0.0, float(top_embed))
    r = max(0.05, float(radius))
    bh = min(max(0.06, float(base_h)), (z1 - z0) * 0.22)
    ch = min(max(0.06, float(capital_h)), (z1 - z0) * 0.22)
    bp = max(0.008, float(base_proj))
    cp = max(0.008, float(capital_proj))
    style_low = str(style or "fluted_round").strip().lower()

    bm_local = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    band_mats: list[int] = []

    if style_low == "stepped_pier":
        hx = 0.5 * (float(width_x) if width_x is not None else (2.0 * r))
        hy = 0.5 * (float(depth_y) if depth_y is not None else (2.0 * r))
        cham = min(0.032, min(hx, hy) * 0.20)
        z_shaft0 = z0 + bh
        z_shaft1 = z1 - ch
        stations_p = [
            (hx + bp, hy + bp, z0, mat_trim),
            (hx + bp, hy + bp, z0 + bh * 0.80, mat_trim),
            (hx, hy, z_shaft0, mat_shaft),
            (hx, hy, z_shaft1, mat_shaft),
            (hx + cp, hy + cp, z1 - ch * 0.72, mat_trim),
            (hx + cp, hy + cp, z_cap_top, mat_trim),
        ]
        shaft_h = z_shaft1 - z_shaft0
        n_sh = max(1, int(math.ceil(shaft_h / max(1.10, min(hx, hy) * 6.0))))
        if n_sh > 1:
            mid_st = [
                (hx, hy, z_shaft0 + shaft_h * (k / n_sh), mat_shaft)
                for k in range(1, n_sh)
            ]
            stations_p = stations_p[:3] + mid_st + stations_p[3:]

        c_y, s_y = math.cos(float(yaw_rad)), math.sin(float(yaw_rad))
        for rx_s, ry_s, zs, mi in stations_p:
            c_loc = min(cham, min(rx_s, ry_s) * 0.22)
            pts_oct = [
                (-rx_s + c_loc, -ry_s), (rx_s - c_loc, -ry_s),
                (rx_s, -ry_s + c_loc), (rx_s, ry_s - c_loc),
                (rx_s - c_loc, ry_s), (-rx_s + c_loc, ry_s),
                (-rx_s, ry_s - c_loc), (-rx_s, -ry_s + c_loc),
            ]
            rg = [
                bm_local.verts.new((cx + px * c_y - py * s_y, cy + px * s_y + py * c_y, zs))
                for px, py in pts_oct
            ]
            rings.append(rg)
            band_mats.append(int(mi))
    else:
        hero_s = tier.resolve_segs("hero")
        n_rad = max(8, hero_s)
        if n_rad % 2 == 1:
            n_rad += 1
        if style_low == "fluted_round":
            half_r = max(4, n_rad // 2)
            req_fl = min(max(4, int(flute_count)), half_r)
            # Snap to closest divisor of `half_r` so every flute has identical symmetric depth & ridge alignment
            divs = [d for d in range(4, half_r + 1) if half_r % d == 0]
            n_fl = min(divs, key=lambda d: abs(d - req_fl)) if divs else half_r
        else:
            n_fl = 0
        f_depth = min(max(0.003, float(flute_depth)), r * 0.14) if n_fl > 0 else 0.0

        z_b1 = z0 + bh * 0.72
        z_b2 = z0 + bh
        z_fl0 = z_b2 + 0.035
        z_c0 = z1 - ch
        z_fl1 = z_c0 - 0.035
        z_c1 = z1 - ch * 0.68
        stations_r: list[tuple[float, float, float, int]] = [
            (z0, r + bp, 0.0, int(mat_trim)),
            (z_b1, r + bp, 0.0, int(mat_trim)),
            (z_b2, r, 0.0, int(mat_shaft)),
            (z_fl0, r, 1.0, int(mat_shaft)),
        ]
        if z_fl1 > z_fl0 + 0.10:
            n_mid = max(1, int(math.ceil((z_fl1 - z_fl0) / 1.40)))
            for k in range(1, n_mid):
                stations_r.append((z_fl0 + (z_fl1 - z_fl0) * (k / n_mid), r, 1.0, int(mat_shaft)))
        stations_r.extend([
            (z_fl1, r, 1.0, int(mat_shaft)),
            (z_c0, r, 0.0, int(mat_trim)),
            (z_c1, r + cp, 0.0, int(mat_trim)),
            (z_cap_top, r + cp, 0.0, int(mat_trim)),
        ])

        for zs, rad_s, fl_w, mi in stations_r:
            rg = []
            for s_i in range(n_rad):
                ang = float(yaw_rad) + math.tau * (s_i / n_rad)
                fl_off = 0.0
                if n_fl > 0 and fl_w > 0.0:
                    fl_off = -fl_w * f_depth * (0.5 - 0.5 * math.cos(n_fl * (ang - float(yaw_rad))))
                rr = rad_s + fl_off
                rg.append(bm_local.verts.new((cx + rr * math.cos(ang), cy + rr * math.sin(ang), zs)))
            rings.append(rg)
            band_mats.append(mi)

    n_rad_eff = len(rings[0])
    for k in range(len(rings) - 1):
        r0, r1 = rings[k], rings[k + 1]
        mi = band_mats[k]
        for s_i in range(n_rad_eff):
            sn = (s_i + 1) % n_rad_eff
            f = bm_local.faces.new((r0[s_i], r0[sn], r1[sn], r1[s_i]))
            f.material_index = mi
            f.smooth = (style_low != "stepped_pier")

    quadflow.cap_ring_coons_quad(bm_local, list(reversed(rings[0])), mat_idx=int(mat_trim), smooth=False)
    quadflow.cap_ring_coons_quad(bm_local, rings[-1], mat_idx=int(mat_trim), smooth=False)
    quadflow.ensure_all_islands_outward(bm_local)
    quadflow._apply_uv_rect_to_faces(bm_local, list(bm_local.faces), "UVMap")
    n_out_faces = len(bm_local.faces)
    _copy_bmesh_into(bm_local, bm)
    bm_local.free()
    return {
        "faces": n_out_faces,
        "style": style_low,
        "radial_segs": n_rad_eff,
        "z_bot": round(z0, 4),
        "z_top": round(z_cap_top, 4),
    }


def add_fluted_column_wrap(
    col: bpy.types.Collection,
    center_xy: tuple[float, float],
    name: str = "Fluted_Column",
    *,
    mats: Sequence[bpy.types.Material | None] | dict[str, Any] | bpy.types.Material | None = None,
    detail_tier: str | dict[str, Any] | None = None,
    asset_set: str = "architecture_trim",
    sharp_angle: float = 35.0,
    **kwargs: Any,
) -> bpy.types.Object:
    """Create a finalized, QA-tagged monolithic fluted column or stepped architectural pier object."""
    mat_list, m_idxs = _resolve_arch_mat_list(mats, ("shaft", "trim"))
    bm = bmesh.new()
    info = add_fluted_column_wrap_bmesh(
        bm,
        center_xy,
        mat_shaft=kwargs.pop("mat_shaft", m_idxs[0]),
        mat_trim=kwargs.pop("mat_trim", m_idxs[1]),
        detail_tier=detail_tier,
        **kwargs,
    )
    zone_meta: dict[int, str] = {}
    quadflow.tag_faces_zone(bm, list(bm.faces), "fluted_column", zone_meta)
    ob = quadflow.finalize_part(
        bm,
        name,
        col,
        mats=mat_list,
        smooth=True,
        sharp_angle=float(sharp_angle),
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
        zone_meta=zone_meta,
    )
    finalize_hard_surface(
        ob,
        bevel_width=0.0,
        sharp_angle_deg=float(sharp_angle),
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    ob["vf_arch_role"] = "pilaster"
    ob["vf_detail_class"] = "arch_shell"
    ob["vf_nested_fit"] = True
    ob["vf_column_style"] = str(info.get("style", "fluted_round"))
    return ob


# ---------------------------------------------------------------------------
# Cylindrical / Curved Host-Shell Survey, Swept Profile Arcs & Fluted Tambour
# ---------------------------------------------------------------------------

def survey_cylindrical_shell_envelope(
    ob: bpy.types.Object,
    z_min: float,
    z_max: float,
    *,
    z_step: float = 0.25,
    center_xy: tuple[float, float] = (0.0, 0.0),
    spike_margin_m: float = 0.020,
    outer_margin_m: float = 0.015,
    angle_samples: int = 360,
    r_start: float = 0.05,
    r_max: float | None = None,
) -> dict[str, Any]:
    """Survey world-space radial inner/outer envelope, slope knees & meridian rib peaks of a curved/conical host shell.

    Casts radial rays outward from `center_xy` at every Z slice from `z_min` to `z_max` (`z_step`) across
    `angle_samples` azimuths (default 360 = 1.0 deg step), measuring exact faceted/ribbed inner & outer radii:
      - `r_in_min`, `r_in_max`, `r_out_min`, `r_out_max`
      - `r_safe_hide_inner_spikes = r_in_min - spike_margin_m` (clears inward pyramid/rib spikes)
      - `r_safe_max_no_exterior_poke = r_out_min - outer_margin_m` (never pokes through exterior valleys!)
      - `slope_knees`: detected piecewise-linear cone/dome `dr/dz` slope changes (`z`, `r_in`, `r_out`, `slope_before`, `slope_after`)
      - `meridian_rib_peaks`: detected periodic azimuth rib/peak angles (in degrees) & inferred fold symmetry count
    """
    from mathutils.bvhtree import BVHTree

    if ob is None or ob.type != "MESH" or ob.data is None:
        raise ValueError("survey_cylindrical_shell_envelope requires a valid Blender MESH object.")

    z0 = float(z_min)
    z1 = float(z_max)
    if z1 < z0:
        z0, z1 = z1, z0
    step = max(0.01, float(z_step))
    cx, cy = float(center_xy[0]), float(center_xy[1])
    n_ang = max(36, int(angle_samples))
    sp_m = max(0.0, float(spike_margin_m))
    out_m = max(0.0, float(outer_margin_m))

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me_ev = ev.to_mesh()
    bm = bmesh.new()
    try:
        bm.from_mesh(me_ev)
    finally:
        ev.to_mesh_clear()

    bmesh.ops.transform(bm, matrix=ob.matrix_world, verts=bm.verts)
    bm.normal_update()
    if len(bm.faces) == 0:
        bm.free()
        return {
            "object_name": ob.name,
            "center_xy": [round(cx, 5), round(cy, 5)],
            "z_min": round(z0, 5),
            "z_max": round(z1, 5),
            "z_step": round(step, 5),
            "slices": [],
            "slope_knees": [],
            "meridian_rib_peaks": [],
            "meridian_rib_count": 0,
        }

    # Estimate generous ray max radius from world-space vertices
    vert_rs = [math.hypot(float(v.co.x) - cx, float(v.co.y) - cy) for v in bm.verts]
    max_r_probe = float(r_max) if r_max is not None else max(2.0, (max(vert_rs) if vert_rs else 10.0) + 2.0)
    r0_probe = max(0.005, float(r_start))

    bvh = BVHTree.FromBMesh(bm)

    # Build deterministic Z sample grid including both endpoints
    z_samples: list[float] = []
    cur_z = z0
    while cur_z < z1 - 1e-6:
        z_samples.append(round(cur_z, 5))
        cur_z += step
    if not z_samples or abs(z_samples[-1] - z1) > 1e-4:
        z_samples.append(round(z1, 5))

    def _raycast_radial_all(z_val: float, rad_ang: float) -> list[float]:
        dx_d, dy_d = math.cos(rad_ang), math.sin(rad_ang)
        d_vec = Vector((dx_d, dy_d, 0.0))
        hits_r: list[float] = []
        r_cur = r0_probe
        for _ in range(24):
            orig = Vector((cx + dx_d * r_cur, cy + dy_d * r_cur, z_val))
            loc, _nrm, _idx, dist = bvh.ray_cast(orig, d_vec, max_r_probe - r_cur)
            if loc is None or dist is None:
                break
            hit_r = r_cur + float(dist)
            hits_r.append(hit_r)
            r_cur = hit_r + 1e-4
            if r_cur >= max_r_probe:
                break
        return hits_r

    slices: list[dict[str, Any]] = []
    # Track per-angle deviation across solid slices for meridian rib / inward valley detection
    ang_dev_sum = [0.0] * n_ang
    ang_dev_cnt = [0] * n_ang
    ang_degs = [round(360.0 * i / float(n_ang), 4) for i in range(n_ang)]
    ang_rads = [math.tau * i / float(n_ang) for i in range(n_ang)]

    for zs in z_samples:
        in_rs: list[float] = []
        out_rs: list[float] = []
        in_by_i: list[tuple[int, float]] = []
        out_by_i: list[tuple[int, float]] = []
        for i in range(n_ang):
            hits = _raycast_radial_all(zs, ang_rads[i])
            if hits:
                r_in = hits[0]
                r_out = hits[-1]
                in_rs.append(r_in)
                out_rs.append(r_out)
                in_by_i.append((i, r_in))
                out_by_i.append((i, r_out))

        row: dict[str, Any] = {
            "z": round(float(zs), 5),
            "solid_angle_fraction": round(len(in_rs) / float(n_ang), 4),
            "hit_count": len(in_rs),
        }
        if in_rs:
            s_in = sorted(in_rs)
            s_out = sorted(out_rs)
            r_in_min = s_in[0]
            r_in_med = s_in[len(s_in) // 2]
            r_in_max = s_in[-1]
            r_out_min = s_out[0]
            r_out_med = s_out[len(s_out) // 2]
            r_out_max = s_out[-1]
            min_in_i = min(in_by_i, key=lambda x: x[1])[0]
            min_out_i = min(out_by_i, key=lambda x: x[1])[0]
            row.update(
                {
                    "r_in_min": round(r_in_min, 5),
                    "r_in_min_deg": ang_degs[min_in_i],
                    "r_in_median": round(r_in_med, 5),
                    "r_in_max": round(r_in_max, 5),
                    "r_out_min": round(r_out_min, 5),
                    "r_out_min_deg": ang_degs[min_out_i],
                    "r_out_median": round(r_out_med, 5),
                    "r_out_max": round(r_out_max, 5),
                    "shell_min_thickness_m": round(r_out_min - r_in_min, 5),
                    "r_safe_hide_inner_spikes": round(r_in_min - sp_m, 5),
                    "r_safe_max_no_exterior_poke": round(r_out_min - out_m, 5),
                }
            )
            # Accumulate inner-profile radial relief for azimuth meridian rib peak detection
            if len(in_rs) >= int(0.5 * n_ang):
                for idx_a, r_v in in_by_i:
                    ang_dev_sum[idx_a] += (r_in_med - r_v)  # Positive where an inward rib/spike protrudes!
                    ang_dev_cnt[idx_a] += 1
        else:
            row.update(
                {
                    "r_in_min": None,
                    "r_in_max": None,
                    "r_out_min": None,
                    "r_out_max": None,
                    "r_safe_hide_inner_spikes": None,
                    "r_safe_max_no_exterior_poke": None,
                }
            )
        slices.append(row)

    # 1. Detect piecewise-linear slope knees (significant change in dr_in/dz or dr_out/dz)
    valid_slices = [s for s in slices if s.get("r_in_median") is not None]
    slope_knees: list[dict[str, Any]] = []
    if len(valid_slices) >= 3:
        # Compare consecutive segment slopes & also inspect mesh vertex ring Z-clusters near slope changes
        seg_slopes: list[tuple[float, float, float]] = []
        for idx in range(len(valid_slices) - 1):
            sa, sb = valid_slices[idx], valid_slices[idx + 1]
            dz_s = float(sb["z"]) - float(sa["z"])
            if dz_s > 1e-5:
                dr_in = (float(sb["r_in_median"]) - float(sa["r_in_median"])) / dz_s
                dr_out = (float(sb["r_out_median"]) - float(sa["r_out_median"])) / dz_s
                seg_slopes.append((float(sa["z"]), float(sb["z"]), dr_in))
        # Identify slope-change transitions (`|d(slope)| > 0.035` -> ~2 deg angle change)
        for idx in range(1, len(valid_slices) - 1):
            s_prev, s_cur, s_nxt = valid_slices[idx - 1], valid_slices[idx], valid_slices[idx + 1]
            dz0 = float(s_cur["z"]) - float(s_prev["z"])
            dz1 = float(s_nxt["z"]) - float(s_cur["z"])
            if dz0 <= 1e-5 or dz1 <= 1e-5:
                continue
            m0_in = (float(s_cur["r_in_median"]) - float(s_prev["r_in_median"])) / dz0
            m1_in = (float(s_nxt["r_in_median"]) - float(s_cur["r_in_median"])) / dz1
            m0_out = (float(s_cur["r_out_median"]) - float(s_prev["r_out_median"])) / dz0
            m1_out = (float(s_nxt["r_out_median"]) - float(s_cur["r_out_median"])) / dz1
            delta_in = abs(m1_in - m0_in)
            delta_out = abs(m1_out - m0_out)
            if max(delta_in, delta_out) >= 0.045:
                # Avoid double-reporting adjacent slices of the same knee (keep sharper local extremum)
                if slope_knees and abs(float(s_cur["z"]) - slope_knees[-1]["z"]) <= step * 1.15:
                    if max(delta_in, delta_out) > slope_knees[-1]["slope_delta_max"]:
                        slope_knees[-1] = {
                            "z": round(float(s_cur["z"]), 5),
                            "r_in_median": s_cur["r_in_median"],
                            "r_out_median": s_cur["r_out_median"],
                            "slope_in_before": round(m0_in, 5),
                            "slope_in_after": round(m1_in, 5),
                            "slope_out_before": round(m0_out, 5),
                            "slope_out_after": round(m1_out, 5),
                            "slope_delta_max": round(max(delta_in, delta_out), 5),
                        }
                else:
                    slope_knees.append(
                        {
                            "z": round(float(s_cur["z"]), 5),
                            "r_in_median": s_cur["r_in_median"],
                            "r_out_median": s_cur["r_out_median"],
                            "slope_in_before": round(m0_in, 5),
                            "slope_in_after": round(m1_in, 5),
                            "slope_out_before": round(m0_out, 5),
                            "slope_out_after": round(m1_out, 5),
                            "slope_delta_max": round(max(delta_in, delta_out), 5),
                        }
                    )

    # 2. Detect azimuth meridian rib peaks (local maxima of inward radial protrusion `r_in_med - r_in`)
    mean_dev = [
        (ang_dev_sum[i] / ang_dev_cnt[i]) if ang_dev_cnt[i] > 0 else 0.0
        for i in range(n_ang)
    ]
    max_dev = max(mean_dev) if mean_dev else 0.0
    min_dev = min(mean_dev) if mean_dev else 0.0
    rib_peaks: list[dict[str, Any]] = []
    # Only flag genuine ribs/meridian peaks when peak-to-valley relief exceeds 5 mm
    if (max_dev - min_dev) >= 0.005:
        thresh = min_dev + 0.55 * (max_dev - min_dev)
        win = max(1, n_ang // 90)
        for i in range(n_ang):
            v_i = mean_dev[i]
            if v_i < thresh:
                continue
            is_peak = True
            for off in range(-win, win + 1):
                if off == 0:
                    continue
                v_nb = mean_dev[(i + off) % n_ang]
                if v_nb > v_i + 1e-7 or (off < 0 and abs(v_nb - v_i) <= 1e-7 and v_nb >= v_i):
                    is_peak = False
                    break
            if is_peak:
                rib_peaks.append(
                    {
                        "deg": ang_degs[i],
                        "inward_protrusion_m": round(v_i, 5),
                    }
                )

    bm.free()

    global_r_in_min = min((float(s["r_in_min"]) for s in valid_slices), default=None)
    global_r_in_max = max((float(s["r_in_max"]) for s in valid_slices), default=None)
    global_r_out_min = min((float(s["r_out_min"]) for s in valid_slices), default=None)
    global_r_out_max = max((float(s["r_out_max"]) for s in valid_slices), default=None)

    return {
        "object_name": ob.name,
        "center_xy": [round(cx, 5), round(cy, 5)],
        "z_min": round(z0, 5),
        "z_max": round(z1, 5),
        "z_step": round(step, 5),
        "spike_margin_m": round(sp_m, 5),
        "outer_margin_m": round(out_m, 5),
        "r_in_min": round(global_r_in_min, 5) if global_r_in_min is not None else None,
        "r_in_max": round(global_r_in_max, 5) if global_r_in_max is not None else None,
        "r_out_min": round(global_r_out_min, 5) if global_r_out_min is not None else None,
        "r_out_max": round(global_r_out_max, 5) if global_r_out_max is not None else None,
        "r_safe_hide_inner_spikes": round(global_r_in_min - sp_m, 5) if global_r_in_min is not None else None,
        "r_safe_max_no_exterior_poke": round(global_r_out_min - out_m, 5) if global_r_out_min is not None else None,
        "slices": slices,
        "slope_knees": slope_knees,
        "meridian_rib_peaks": rib_peaks,
        "meridian_rib_count": len(rib_peaks),
    }


def add_swept_profile_arc_bmesh(
    bm: bmesh.types.BMesh,
    profile_rz: Sequence[tuple[float, float]],
    ang_start: float,
    ang_end: float,
    segs: int,
    *,
    center_xy: tuple[float, float] = (0.0, 0.0),
    mat_idx: int = 0,
    mat_per_seg: Sequence[int] | None = None,
    cap_ends: bool = True,
    closed: bool = False,
    smooth: bool = True,
    weld_dist: float = 1e-5,
) -> list[bmesh.types.BMFace]:
    """Sweep any closed multi-point 2D `(r, z)` architectural profile around a circular arc as ONE welded manifold.

    Eliminates stacked disconnected rings on curved baseboards, stepped crown cornices, curved waterfall
    bars/desks, revolving floor tracks, sloped perimeter convector sills, and curved ceiling coffers:
      - 100% pure-quad sweep side walls with continuous cylindrical UVs (`ZERO_UV == 0`).
      - Open end-caps use pure-quad Coons caps (`quadflow.cap_ring_coons_quad`) for even-length rings >= 8,
        pure quad for `m == 4`, or clean boundary-preserving `_cap_polygon_2d_clean` (0 ngons, 0 starbursts!).
      - Enforces strictly positive outward signed volume via `quadflow.ensure_all_islands_outward`.
    """
    prof = [(float(r), float(z)) for r, z in profile_rz]
    m = len(prof)
    n_segs = int(segs)
    if m < 3 or n_segs < 1:
        return []

    cx, cy = float(center_xy[0]), float(center_xy[1])
    a0 = float(ang_start)
    a1 = float(ang_end)
    d_ang = a1 - a0
    if abs(d_ang) < 1e-6:
        return []

    is_full = bool(closed) or abs(abs(d_ang) - math.tau) < 1e-4
    if is_full and abs(abs(d_ang) - math.tau) >= 1e-4:
        d_ang = math.tau if d_ang >= 0.0 else -math.tau
    if is_full:
        n_segs = max(3, n_segs)

    # Signed area in (r, z): positive = CCW in (r, z). Outward side winding depends on area2 * d_ang.
    area2 = sum(
        prof[k][0] * prof[(k + 1) % m][1] - prof[(k + 1) % m][0] * prof[k][1]
        for k in range(m)
    )
    flip_quads = (area2 * d_ang) > 0.0

    # Cumulative profile arclength for clean proportional UVs
    prof_s = [0.0]
    for k in range(m):
        kn = (k + 1) % m
        prof_s.append(prof_s[-1] + math.hypot(prof[kn][0] - prof[k][0], prof[kn][1] - prof[k][1]))
    prof_perim = max(1e-5, prof_s[-1])
    r_mean = max(0.05, sum(abs(r) for r, _ in prof) / float(m))
    arc_len = max(1e-4, abs(d_ang) * r_mean)

    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")

    n_rings = n_segs if is_full else (n_segs + 1)
    rings: list[list[bmesh.types.BMVert]] = []
    for i in range(n_rings):
        ang = a0 + d_ang * (i / float(n_segs))
        ca, sa = math.cos(ang), math.sin(ang)
        rings.append([bm_local.verts.new((cx + r * ca, cy + r * sa, z)) for r, z in prof])

    denom = max(arc_len, prof_perim, 1e-4)
    u_span = 0.996 * (arc_len / denom)
    v_span = 0.996 * (prof_perim / denom)

    for i in range(n_segs):
        ra = rings[i]
        rb = rings[(i + 1) % n_rings]
        u0 = 0.002 + u_span * (i / float(n_segs))
        u1 = 0.002 + u_span * ((i + 1) / float(n_segs))
        for k in range(m):
            kn = (k + 1) % m
            mi = int(mat_per_seg[k]) if (mat_per_seg is not None and k < len(mat_per_seg)) else int(mat_idx)
            v0 = 0.002 + v_span * (prof_s[k] / prof_perim)
            v1 = 0.002 + v_span * (prof_s[k + 1] / prof_perim)
            if flip_quads:
                verts_q = (ra[kn], ra[k], rb[k], rb[kn])
                uvs_q = ((u0, v1), (u0, v0), (u1, v0), (u1, v1))
            else:
                verts_q = (ra[k], ra[kn], rb[kn], rb[k])
                uvs_q = ((u0, v0), (u0, v1), (u1, v1), (u1, v0))
            f = bm_local.faces.new(verts_q)
            f.material_index = mi
            f.smooth = bool(smooth)
            for lp, uvc in zip(f.loops, uvs_q):
                lp[uv_lay].uv = uvc

    if not is_full and cap_ends:
        cap_m = int(mat_idx)
        r_min_p = min(p[0] for p in prof)
        z_min_p = min(p[1] for p in prof)
        r_span_p = max(1e-5, max(p[0] for p in prof) - r_min_p)
        z_span_p = max(1e-5, max(p[1] for p in prof) - z_min_p)

        # Normalize 2D profile to CCW for `_cap_polygon_2d_clean` when needed
        ccw_prof = list(prof) if area2 >= 0.0 else list(reversed(prof))
        cap_2d_pts, cap_2d_faces = (None, None)
        if m > 4 and not (m >= 8 and m % 2 == 0):
            cap_2d_pts, cap_2d_faces = _cap_polygon_2d_clean(ccw_prof)

        for end_idx, is_start in ((0, True), (-1, False)):
            ring_v = rings[end_idx]
            ang_e = a0 if is_start else a1
            ca_e, sa_e = math.cos(ang_e), math.sin(ang_e)
            # Determine outward cap orientation matching side-wall orientation
            use_rev = (not flip_quads) if is_start else flip_quads
            if m == 3 or m == 4:
                cv = list(reversed(ring_v)) if use_rev else list(ring_v)
                fc = bm_local.faces.new(cv)
                fc.material_index = cap_m
                fc.smooth = False
                for lp in fc.loops:
                    # Project onto local (r, z) for clean cap UV
                    rc = (lp.vert.co.x - cx) * ca_e + (lp.vert.co.y - cy) * sa_e
                    lp[uv_lay].uv = (
                        0.002 + 0.996 * max(0.0, min(1.0, (rc - r_min_p) / r_span_p)),
                        0.002 + 0.996 * max(0.0, min(1.0, (lp.vert.co.z - z_min_p) / z_span_p)),
                    )
            elif m >= 8 and m % 2 == 0:
                # 100% pure-quad Coons cap (0 tris, 0 ngons!)
                ring_ord = list(reversed(ring_v)) if use_rev else list(ring_v)
                res_cap = quadflow.cap_ring_coons_quad(
                    bm_local,
                    ring_ord,
                    flip_winding=False,
                    uv_lay=uv_lay,
                    uv_box=(0.002, 0.002, 0.998, 0.998),
                    mat_idx=cap_m,
                    smooth=False,
                )
                for fc in res_cap.get("faces", ()):
                    for lp in fc.loops:
                        rc = (lp.vert.co.x - cx) * ca_e + (lp.vert.co.y - cy) * sa_e
                        lp[uv_lay].uv = (
                            0.002 + 0.996 * max(0.0, min(1.0, (rc - r_min_p) / r_span_p)),
                            0.002 + 0.996 * max(0.0, min(1.0, (lp.vert.co.z - z_min_p) / z_span_p)),
                        )
            else:
                # Odd m >= 5: boundary-exact clean quad-paired cap (0 ngons, 0 starbursts!)
                assert cap_2d_pts is not None and cap_2d_faces is not None
                base_ring = list(ring_v) if area2 >= 0.0 else list(reversed(ring_v))
                all_v = list(base_ring)
                for p_r, p_z in cap_2d_pts[m:]:
                    all_v.append(bm_local.verts.new((cx + p_r * ca_e, cy + p_r * sa_e, p_z)))
                # Reverse cap faces relative to CCW when cap outward normal points along -theta vs +theta
                flip_ccw = (d_ang > 0.0) if is_start else (d_ang < 0.0)
                for f_idxs in cap_2d_faces:
                    ord_i = tuple(reversed(f_idxs)) if flip_ccw else f_idxs
                    fc = bm_local.faces.new([all_v[ii] for ii in ord_i])
                    fc.material_index = cap_m
                    fc.smooth = False
                    for lp, ii in zip(fc.loops, ord_i):
                        p_r, p_z = cap_2d_pts[ii]
                        lp[uv_lay].uv = (
                            0.002 + 0.996 * max(0.0, min(1.0, (p_r - r_min_p) / r_span_p)),
                            0.002 + 0.996 * max(0.0, min(1.0, (p_z - z_min_p) / z_span_p)),
                        )

    if weld_dist and float(weld_dist) > 0.0:
        bmesh.ops.remove_doubles(bm_local, verts=list(bm_local.verts), dist=float(weld_dist))
    quadflow.ensure_all_islands_outward(bm_local)
    bm_local.normal_update()

    # Copy into target `bm`, preserving UVMap & smooth flags, and return the newly created faces
    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    vmap = {v: bm.verts.new(v.co) for v in bm_local.verts}
    created: list[bmesh.types.BMFace] = []
    for f in bm_local.faces:
        nf = bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        for lp_src, lp_dst in zip(f.loops, nf.loops):
            lp_dst[dst_uv].uv = lp_src[uv_lay].uv
        created.append(nf)
    bm_local.free()
    return created


def add_fluted_tambour_arc_bmesh(
    bm: bmesh.types.BMesh,
    r_base: float,
    z0: float,
    z1: float,
    ang_start: float,
    ang_end: float,
    flute_count: int,
    *,
    flute_depth: float = 0.014,
    center_xy: tuple[float, float] = (0.0, 0.0),
    wall_thick: float = 0.04,
    mat_idx: int = 0,
    cap_ends: bool = True,
    flute_style: str = "half_round",
    segs_per_flute: int = 4,
    outward: bool = True,
    mat_back: int | None = None,
    smooth: bool = True,
) -> list[bmesh.types.BMFace]:
    """Build ONE welded watertight pure-quad 3D fluted tambour wall / counter cladding arc.

    Real sculpted architectural wood/stone fluting (`half_round`, `concave`, or `beveled_rib`) as a
    single welded closed pure-quad manifold (`0` ngons, `0` disconnected sticks, outward signed volume,
    continuous cylindrical UVs) — anti-flat-texture-stripes craft!
    """
    n_fl = int(flute_count)
    d_ang = float(ang_end) - float(ang_start)
    if n_fl < 1 or abs(d_ang) < 1e-6 or abs(float(z1) - float(z0)) < 1e-5:
        return []

    zb, zt = (float(z0), float(z1)) if float(z1) > float(z0) else (float(z1), float(z0))
    cx, cy = float(center_xy[0]), float(center_xy[1])
    is_full = abs(abs(d_ang) - math.tau) < 1e-4
    sgn = 1.0 if outward else -1.0
    r_b = float(r_base)
    r_bk = r_b - sgn * max(0.002, float(wall_thick))
    f_dep = max(0.001, float(flute_depth))
    m_front = int(mat_idx)
    m_bk = int(mat_idx if mat_back is None else mat_back)
    style = str(flute_style or "half_round").strip().lower()

    spf = max(2, int(segs_per_flute))
    total_steps = n_fl * spf
    n_pts = total_steps if is_full else (total_steps + 1)

    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")

    front_bot: list[bmesh.types.BMVert] = []
    front_top: list[bmesh.types.BMVert] = []
    back_bot: list[bmesh.types.BMVert] = []
    back_top: list[bmesh.types.BMVert] = []

    for i in range(n_pts):
        ang = float(ang_start) + d_ang * (i / float(total_steps))
        ca, sa = math.cos(ang), math.sin(ang)
        u_f = (i % spf) / float(spf)
        if not is_full and i == n_pts - 1:
            u_f = 0.0
        if style == "concave":
            disp = (1.0 - math.sin(u_f * math.pi)) * f_dep
        elif style == "beveled_rib":
            if u_f < 0.18 or u_f > 0.82:
                disp = 0.0
            elif u_f < 0.30:
                disp = ((u_f - 0.18) / 0.12) * f_dep
            elif u_f > 0.70:
                disp = ((0.82 - u_f) / 0.12) * f_dep
            else:
                disp = f_dep
        else:
            disp = math.sin(u_f * math.pi) * f_dep

        rf = r_b + sgn * disp
        front_bot.append(bm_local.verts.new((cx + rf * ca, cy + rf * sa, zb)))
        front_top.append(bm_local.verts.new((cx + rf * ca, cy + rf * sa, zt)))
        back_bot.append(bm_local.verts.new((cx + r_bk * ca, cy + r_bk * sa, zb)))
        back_top.append(bm_local.verts.new((cx + r_bk * ca, cy + r_bk * sa, zt)))

    for i in range(total_steps):
        j = (i + 1) % n_pts
        u0 = 0.002 + 0.996 * (i / float(total_steps))
        u1 = 0.002 + 0.996 * ((i + 1) / float(total_steps))

        f_fr = bm_local.faces.new((front_bot[i], front_bot[j], front_top[j], front_top[i]))
        f_bk = bm_local.faces.new((back_bot[j], back_bot[i], back_top[i], back_top[j]))
        f_tp = bm_local.faces.new((front_top[i], front_top[j], back_top[j], back_top[i]))
        f_bt = bm_local.faces.new((back_bot[i], back_bot[j], front_bot[j], front_bot[i]))

        f_fr.material_index = m_front
        f_tp.material_index = m_front
        f_bt.material_index = m_bk
        f_bk.material_index = m_bk
        f_fr.smooth = bool(smooth)
        f_bk.smooth = bool(smooth)
        f_tp.smooth = False
        f_bt.smooth = False

        for lp, uvc in zip(f_fr.loops, ((u0, 0.002), (u1, 0.002), (u1, 0.998), (u0, 0.998))):
            lp[uv_lay].uv = uvc
        for lp, uvc in zip(f_bk.loops, ((u1, 0.002), (u0, 0.002), (u0, 0.998), (u1, 0.998))):
            lp[uv_lay].uv = uvc
        for lp, uvc in zip(f_tp.loops, ((u0, 0.002), (u1, 0.002), (u1, 0.120), (u0, 0.120))):
            lp[uv_lay].uv = uvc
        for lp, uvc in zip(f_bt.loops, ((u0, 0.002), (u1, 0.002), (u1, 0.120), (u0, 0.120))):
            lp[uv_lay].uv = uvc

    if not is_full and cap_ends:
        f_s = bm_local.faces.new((back_bot[0], front_bot[0], front_top[0], back_top[0]))
        f_e = bm_local.faces.new((front_bot[-1], back_bot[-1], back_top[-1], front_top[-1]))
        for fc in (f_s, f_e):
            fc.material_index = m_front
            fc.smooth = False
            for lp, uvc in zip(fc.loops, ((0.002, 0.002), (0.120, 0.002), (0.120, 0.998), (0.002, 0.998))):
                lp[uv_lay].uv = uvc

    quadflow.ensure_all_islands_outward(bm_local)
    bm_local.normal_update()

    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    vmap = {v: bm.verts.new(v.co) for v in bm_local.verts}
    created: list[bmesh.types.BMFace] = []
    for f in bm_local.faces:
        nf = bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        for lp_src, lp_dst in zip(f.loops, nf.loops):
            lp_dst[dst_uv].uv = lp_src[uv_lay].uv
        created.append(nf)
    bm_local.free()
    return created


# ---------------------------------------------------------------------------
# finalize_hard_surface — Verified Blender 5.2/5.3 Bevel + Weighted Normal Stack
# ---------------------------------------------------------------------------

def finalize_hard_surface(
    ob: bpy.types.Object,
    bevel_width: float = 0.004,
    bevel_segs: int | None = None,
    sharp_angle_deg: float = 35.0,
    *,
    detail_tier: str | dict[str, Any] | None = None,
    triangulate: bool = False,
    triangulate_ngons_only: bool = True,
    keep_quads: bool | None = None,
    weld_tol: float = 1e-5,
    clean_coplanar_loops: bool = False,
    preserve_bay_boundaries: bool = True,
    max_quad_aspect: float = 8.0,
    use_modifier_stack: bool = True,
    allow_sharp_edges: bool = False,
    weighted_normal_mode: str = "FACE_AREA",
    weighted_normal_weight: int = 50,
) -> bpy.types.Object:
    """Apply verified Blender 5.2/5.3 hard-surface stack: Bevel (`MITER_ARC`) -> Ngon-only/Full Triangulate -> Shade Smooth + `VF_EdgeSplit` -> `VF_WeightedNormal` (v3.3).

    Defaults to `use_modifier_stack=True, allow_sharp_edges=False` (Velum Forge v3.3 Smooth Rounded
    Shading standard: ZERO stamped `sharp_edge` marks, all faces smooth, non-destructive `EDGE_SPLIT`
    strictly before `WEIGHTED_NORMAL` (`mode='FACE_AREA'`, `weight=50`, `keep_sharp=False`)).
    Set `allow_sharp_edges=True` ONLY when machined CAD planar creases strictly require sharp tags.
    """
    if ob is None or ob.type != "MESH" or ob.data is None:
        return ob
    if keep_quads is not None:
        triangulate = not bool(keep_quads)
        triangulate_ngons_only = bool(keep_quads)

    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    b_segs = int(bevel_segs) if bevel_segs is not None else int(tier.bevel_segs)
    sharp_rad = math.radians(float(sharp_angle_deg))

    core.ensure_object_mode()

    # Pre-clean bmesh (weld + outward signed volume + optional redundant coplanar loop collapse)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    quadflow.ensure_all_islands_outward(bm)
    if clean_coplanar_loops:
        quadflow.dissolve_redundant_coplanar_loops(
            bm,
            preserve_bay_boundaries=preserve_bay_boundaries,
            max_quad_aspect=max_quad_aspect,
        )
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

    # v3.3: Strip any pre-existing shading-only modifiers (EDGE_SPLIT / WEIGHTED_NORMAL) BEFORE baking
    # topological modifiers (BEVEL / TRIANGULATE) so EDGE_SPLIT is NEVER baked into raw mesh boundary edges!
    for _smd in [m for m in ob.modifiers if m.type in ("EDGE_SPLIT", "WEIGHTED_NORMAL")]:
        ob.modifiers.remove(_smd)

    # Pass 1: Angle Bevel (`MITER_ARC`) baked so newly generated chamfer loops exist cleanly in base topology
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

    if allow_sharp_edges or not use_modifier_stack:
        # Explicit opt-out path (e.g. machined CAD B-Rep planar creases)
        me = ob.data
        if len(me.polygons) > 0:
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            if allow_sharp_edges:
                try:
                    me.set_sharp_from_angle(angle=sharp_rad)
                except AttributeError:
                    pass
        me.update()

        mod_wn = ob.modifiers.new("VF_WeightedNormal", "WEIGHTED_NORMAL")
        mod_wn.mode = "FACE_AREA_WITH_ANGLE"
        mod_wn.weight = int(weighted_normal_weight)
        mod_wn.keep_sharp = bool(allow_sharp_edges)

        if triangulate:
            mod_tri = ob.modifiers.new("VF_Triangulate", "TRIANGULATE")
            mod_tri.quad_method = "FIXED"
            mod_tri.ngon_method = "BEAUTY"
            if hasattr(mod_tri, "min_vertices"):
                mod_tri.min_vertices = 4
            if hasattr(mod_tri, "keep_custom_normals"):
                mod_tri.keep_custom_normals = True
        elif triangulate_ngons_only:
            mod_tri = ob.modifiers.new("VF_TriangulateNgons", "TRIANGULATE")
            mod_tri.quad_method = "FIXED"
            mod_tri.ngon_method = "BEAUTY"
            if hasattr(mod_tri, "min_vertices"):
                mod_tri.min_vertices = 5
            if hasattr(mod_tri, "keep_custom_normals"):
                mod_tri.keep_custom_normals = True

        _bake_modifiers()
        if len(ob.data.uv_layers) > 0:
            _repair_mesh_uvs_in_place(ob.data)
            ob.data.update()
        return ob

    # Pass 2 (Default v3.3): Bake optional triangulate onto base mesh, repair UVs, then attach live
    # `VF_EdgeSplit` -> `VF_WeightedNormal` with ZERO stamped `sharp_edge` marks!
    if triangulate or triangulate_ngons_only:
        mod_tri = ob.modifiers.new("VF_Triangulate" if triangulate else "VF_TriangulateNgons", "TRIANGULATE")
        mod_tri.quad_method = "FIXED"
        mod_tri.ngon_method = "BEAUTY"
        if hasattr(mod_tri, "min_vertices"):
            mod_tri.min_vertices = 4 if triangulate else 5
        _bake_modifiers()

    if len(ob.data.uv_layers) > 0:
        _repair_mesh_uvs_in_place(ob.data)
        ob.data.update()

    from . import geo as vf_geo

    vf_geo.apply_smooth_rounded_shading(
        ob,
        split_angle_deg=float(sharp_angle_deg),
        weighted_normal_weight=int(weighted_normal_weight),
        weighted_normal_mode=str(weighted_normal_mode or "FACE_AREA"),
        keep_sharp=False,
        clear_sharp=True,
    )
    return ob


# ---------------------------------------------------------------------------
# v3.2 Universal Interior Realism Primitives (`vflib.arch.*`)
# ---------------------------------------------------------------------------

def _v32_angle_in_sector_rad(ang: float, a0: float, a1: float) -> bool:
    """Return True if `ang` falls inside CCW angular sector `[a0, a1]` (handles wrap-around)."""
    d = float(ang) % math.tau
    s0 = float(a0) % math.tau
    s1 = float(a1) % math.tau
    if abs((float(a1) - float(a0))) >= math.tau - 1e-6:
        return True
    if s0 <= s1:
        return s0 <= d <= s1
    return d >= s0 or d <= s1


def _v32_copy_local_bmesh_into(
    bm_dst: bmesh.types.BMesh,
    bm_src: bmesh.types.BMesh,
    *,
    zone_name: str | None = None,
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Copy a local BMesh (preserving UVs, material indices, smoothness) into `bm_dst` and tag zones."""
    quadflow.ensure_all_islands_outward(bm_src)
    bm_src.normal_update()
    src_uv = bm_src.loops.layers.uv.get("UVMap") or bm_src.loops.layers.uv.active
    dst_uv = bm_dst.loops.layers.uv.get("UVMap") or bm_dst.loops.layers.uv.new("UVMap")

    vmap = {v: bm_dst.verts.new(v.co) for v in bm_src.verts}
    created: list[bmesh.types.BMFace] = []
    for f in bm_src.faces:
        nf = bm_dst.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        if src_uv is not None:
            for lp_s, lp_d in zip(f.loops, nf.loops):
                lp_d[dst_uv].uv = lp_s[src_uv].uv
        created.append(nf)
    if zone_name and created:
        quadflow.tag_faces_zone(bm_dst, created, zone_name, zone_meta)
    return created


def _v32_apply_box_uvs(bm: bmesh.types.BMesh, uv_lay, faces, *, uv_scale: float = 1.0) -> None:
    """Assign clean non-zero planar/box UVs to `faces`."""
    scl = max(1e-4, float(uv_scale))
    for f in faces:
        n = f.normal
        ax, ay, az = abs(float(n.x)), abs(float(n.y)), abs(float(n.z))
        for lp in f.loops:
            co = lp.vert.co
            if az >= ax and az >= ay:
                lp[uv_lay].uv = (float(co.x) * scl, float(co.y) * scl)
            elif ax >= ay and ax >= az:
                lp[uv_lay].uv = (float(co.y) * scl, float(co.z) * scl)
            else:
                lp[uv_lay].uv = (float(co.x) * scl, float(co.z) * scl)


def add_concentric_ring_floor_bmesh(
    bm: bmesh.types.BMesh,
    *,
    center_xy: tuple[float, float] = (0.0, 0.0),
    z_top: float,
    thickness: float,
    rings: list[dict[str, Any]],
    segs: int = 120,
    ang_phase_rad: float = 0.0,
    divider_strips: list[dict[str, Any]] | None = None,
    weld_shared_radii: bool = True,
    uv_scale: float = 1.0,
    zone_prefix: str = "concentric_floor",
    strict: bool = False,
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build multi-zone concentric circular/annular floors on ONE locked shared angular grid (v3.2).

    Prevents crossing polygonal seams and Z-fighting overlaps across concentric floor rings,
    material transitions, inlaid brass divider strips, and quantized stairwell cutout sectors:
      - ALL rings & divider strips share ONE exact `(segs, ang_phase_rad)` angular grid.
      - Automatically enforces `segs >= max(36, ceil(2*pi*max_r / 0.35))` (or raises `ValueError`
        if `strict=True`).
      - Automatically splits/trims floor rings around `divider_strips` and welds shared `(r, z, i)`
        vertices 1-to-1 when `weld_shared_radii=True` -> ZERO crossing 2D edges & pure quads!
    """
    if not rings:
        return {"faces": [], "segs": int(segs), "ang_phase_rad": float(ang_phase_rad), "band_count": 0}
    thick = max(0.005, float(thickness))
    zt_base = float(z_top)
    zb_base = zt_base - thick
    cx, cy = float(center_xy[0]), float(center_xy[1])
    phase = float(ang_phase_rad)

    max_r = max(float(r["r_out"]) for r in rings)
    min_segs = max(36, int(math.ceil(math.tau * max_r / 0.35)))
    if min_segs % 2 == 1:
        min_segs += 1
    eff_segs = int(segs)
    if eff_segs < min_segs:
        if strict:
            raise ValueError(
                f"add_concentric_ring_floor_bmesh: segs={eff_segs} < required {min_segs} for max_r={max_r:.2f}m"
            )
        eff_segs = min_segs
    if eff_segs % 2 == 1:
        eff_segs += 1

    # Normalize rings and split around any inlaid divider_strips so ZERO coplanar overlap occurs!
    raw_bands: list[dict[str, Any]] = []
    for idx, rspec in enumerate(rings):
        r0 = max(0.0, float(rspec["r_in"]))
        r1 = float(rspec["r_out"])
        if r1 <= r0 + 1e-5:
            continue
        raw_bands.append({
            "r_in": r0,
            "r_out": r1,
            "mat_idx": int(rspec.get("mat_idx", 0)),
            "mat_side_idx": int(rspec.get("mat_side_idx", rspec.get("mat_idx", 0))),
            "mat_bot_idx": int(rspec.get("mat_bot_idx", rspec.get("mat_idx", 0))),
            "z_top": zt_base + float(rspec.get("z_offset", 0.0)),
            "z_bot": zb_base,
            "cutout_sectors": list(rspec.get("cutout_sectors") or ()),
            "zone_name": str(rspec.get("zone_name") or f"{zone_prefix}_ring_{idx}"),
            "is_divider": False,
        })

    if divider_strips:
        for d_idx, dspec in enumerate(divider_strips):
            rd = float(dspec["radius"])
            hw = 0.5 * max(0.004, float(dspec.get("width", 0.024)))
            dr0, dr1 = max(0.0, rd - hw), rd + hw
            d_mat = int(dspec.get("mat_idx", 0))
            d_ztop = zt_base + float(dspec.get("z_raise", 0.0015))
            d_cuts = list(dspec.get("cutout_sectors") or ())
            next_bands: list[dict[str, Any]] = []
            for b in raw_bands:
                if b["is_divider"] or b["r_out"] <= dr0 + 1e-5 or b["r_in"] >= dr1 - 1e-5:
                    next_bands.append(b)
                    continue
                # Split band around [dr0, dr1] and inherit cutouts for divider
                if not d_cuts and b["cutout_sectors"]:
                    d_cuts = list(b["cutout_sectors"])
                if b["r_in"] < dr0 - 1e-5:
                    b_lo = dict(b)
                    b_lo["r_out"] = dr0
                    next_bands.append(b_lo)
                if b["r_out"] > dr1 + 1e-5:
                    b_hi = dict(b)
                    b_hi["r_in"] = dr1
                    next_bands.append(b_hi)
            next_bands.append({
                "r_in": dr0,
                "r_out": dr1,
                "mat_idx": d_mat,
                "mat_side_idx": d_mat,
                "mat_bot_idx": d_mat,
                "z_top": d_ztop,
                "z_bot": zb_base,
                "cutout_sectors": d_cuts,
                "zone_name": str(dspec.get("zone_name") or f"{zone_prefix}_divider_{d_idx}"),
                "is_divider": True,
            })
            raw_bands = next_bands

    raw_bands.sort(key=lambda b: (b["r_in"], b["r_out"]))
    if not raw_bands:
        return {"faces": [], "segs": eff_segs, "ang_phase_rad": phase, "band_count": 0}

    # Precompute active sector mask per band on the ONE locked angular grid
    d_ang = math.tau / float(eff_segs)
    angs = [phase + i * d_ang for i in range(eff_segs)]
    cos_a = [math.cos(a) for a in angs]
    sin_a = [math.sin(a) for a in angs]

    band_active: list[list[bool]] = []
    for b in raw_bands:
        cuts = b["cutout_sectors"]
        act = []
        for i in range(eff_segs):
            a_mid = phase + (i + 0.5) * d_ang
            skipped = any(_v32_angle_in_sector_rad(a_mid, c0, c1) for c0, c1 in cuts)
            act.append(not skipped)
        band_active.append(act)

    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")
    scl = max(1e-4, float(uv_scale))

    # Vertex cache keyed by quantized (r, z, i) when welding shared radii across adjacent rings
    v_cache: dict[tuple[int, int, int], bmesh.types.BMVert] = {}

    def _get_vert(r_val: float, z_val: float, i_idx: int, band_key: int) -> bmesh.types.BMVert:
        ii = i_idx % eff_segs
        if weld_shared_radii:
            key = (int(round(r_val * 100000.0)), int(round(z_val * 100000.0)), ii)
            v = v_cache.get(key)
            if v is not None:
                return v
            v = bm_local.verts.new((cx + r_val * cos_a[ii], cy + r_val * sin_a[ii], z_val))
            v_cache[key] = v
            return v
        return bm_local.verts.new((cx + r_val * cos_a[ii], cy + r_val * sin_a[ii], z_val))

    # Track per-band faces for zone tagging
    band_face_groups: list[tuple[str, list[bmesh.types.BMFace]]] = []
    shared_radii: list[float] = []
    # Collect distinct quantized z_top elevations so welded multi-step rings & cutouts stay T-junction-free
    z_top_by_key: dict[int, float] = {}
    for bb in raw_bands:
        zv = float(bb["z_top"])
        z_top_by_key.setdefault(int(round(zv * 100000.0)), zv)
    all_z_tops = sorted(z_top_by_key.values())

    for bi, b in enumerate(raw_bands):
        r0 = float(b["r_in"])
        r1 = float(b["r_out"])
        zt = float(b["z_top"])
        zb = float(b["z_bot"])
        m_top = int(b["mat_idx"])
        m_side = int(b["mat_side_idx"])
        m_bot = int(b["mat_bot_idx"])
        act = band_active[bi]
        bfaces: list[bmesh.types.BMFace] = []

        # Determine if inner/outer radii are shared with adjacent bands when welding
        prev_b = raw_bands[bi - 1] if bi > 0 else None
        next_b = raw_bands[bi + 1] if (bi + 1) < len(raw_bands) else None
        prev_shares_r0 = (
            weld_shared_radii
            and prev_b is not None
            and abs(float(prev_b["r_out"]) - r0) < 1e-4
        )
        next_shares_r1 = (
            weld_shared_radii
            and next_b is not None
            and abs(float(next_b["r_in"]) - r1) < 1e-4
        )
        if prev_shares_r0:
            shared_radii.append(r0)

        # If r0 == 0 (full center disc with no cutouts), build outer annulus + Coons quad center cap
        use_center_disc = (r0 < 1e-4) and all(act)
        r0_eff = max(0.02, r1 * 0.12) if use_center_disc else max(1e-4, r0)

        # Subdivide vertical walls at every intermediate welded z_top so stepped rings & cutouts share verts 1-to-1
        z_levels = (
            [zb] + [zv for zv in all_z_tops if zb + 1e-5 < zv < zt - 1e-5] + [zt]
            if (weld_shared_radii and (prev_shares_r0 or next_shares_r1))
            else [zb, zt]
        )

        # Pre-allocate rings for this band (reusing welded verts across shared radii!)
        v_in_z = [[_get_vert(r0_eff, zv, i, bi) for i in range(eff_segs)] for zv in z_levels]
        v_out_z = [[_get_vert(r1, zv, i, bi) for i in range(eff_segs)] for zv in z_levels]
        v_in_b = v_in_z[0]
        v_in_t = v_in_z[-1]
        v_out_b = v_out_z[0]
        v_out_t = v_out_z[-1]

        if use_center_disc:
            cap_t = quadflow.cap_ring_coons_quad(bm_local, v_in_t, flip_winding=False, mat_idx=m_top, smooth=False)
            cap_b = quadflow.cap_ring_coons_quad(bm_local, v_in_b, flip_winding=True, mat_idx=m_bot, smooth=False)
            for fc in cap_t.get("faces", ()) + cap_b.get("faces", ()):
                bfaces.append(fc)

        for i in range(eff_segs):
            if not act[i]:
                continue
            j = (i + 1) % eff_segs

            # Top (+Z) & bottom (-Z) annular quads
            ft = bm_local.faces.new((v_in_t[i], v_out_t[i], v_out_t[j], v_in_t[j]))
            ft.material_index = m_top
            ft.smooth = False
            fb = bm_local.faces.new((v_in_b[j], v_out_b[j], v_out_b[i], v_in_b[i]))
            fb.material_index = m_bot
            fb.smooth = False
            bfaces.extend((ft, fb))

            # Inner vertical perimeter wall (-r outward normal; omitted when welded flush to active prev band)
            if not use_center_disc:
                adj_prev_active = prev_shares_r0 and band_active[bi - 1][i]
                if not adj_prev_active:
                    for k in range(len(z_levels) - 1):
                        fw = bm_local.faces.new((v_in_z[k][j], v_in_z[k][i], v_in_z[k + 1][i], v_in_z[k + 1][j]))
                        fw.material_index = m_side
                        fw.smooth = True
                        bfaces.append(fw)
                elif prev_b is not None and zt > float(prev_b["z_top"]) + 1e-5:
                    # Connect top height step (e.g. slightly raised brass divider or stepped floor ring) watertightly
                    zt_prev = float(prev_b["z_top"])
                    step_start = next(
                        (k for k, zv in enumerate(z_levels) if abs(zv - zt_prev) <= 1.5e-5),
                        None,
                    )
                    if step_start is not None:
                        for k in range(step_start, len(z_levels) - 1):
                            fs_w = bm_local.faces.new(
                                (v_in_z[k][j], v_in_z[k][i], v_in_z[k + 1][i], v_in_z[k + 1][j])
                            )
                            fs_w.material_index = m_side
                            fs_w.smooth = False
                            bfaces.append(fs_w)
                    else:
                        vp0 = _get_vert(r0_eff, zt_prev, i, bi - 1)
                        vp1 = _get_vert(r0_eff, zt_prev, j, bi - 1)
                        fs_w = bm_local.faces.new((vp1, vp0, v_in_t[i], v_in_t[j]))
                        fs_w.material_index = m_side
                        fs_w.smooth = False
                        bfaces.append(fs_w)

            # Outer vertical perimeter wall (+r outward normal; omitted when welded flush to active next band)
            adj_next_active = next_shares_r1 and band_active[bi + 1][i]
            if not adj_next_active:
                for k in range(len(z_levels) - 1):
                    fw = bm_local.faces.new((v_out_z[k][i], v_out_z[k][j], v_out_z[k + 1][j], v_out_z[k + 1][i]))
                    fw.material_index = m_side
                    fw.smooth = True
                    bfaces.append(fw)
            elif next_b is not None and zt > float(next_b["z_top"]) + 1e-5:
                zt_next = float(next_b["z_top"])
                step_start = next(
                    (k for k, zv in enumerate(z_levels) if abs(zv - zt_next) <= 1.5e-5),
                    None,
                )
                if step_start is not None:
                    for k in range(step_start, len(z_levels) - 1):
                        fs_w = bm_local.faces.new(
                            (v_out_z[k][i], v_out_z[k][j], v_out_z[k + 1][j], v_out_z[k + 1][i])
                        )
                        fs_w.material_index = m_side
                        fs_w.smooth = False
                        bfaces.append(fs_w)
                else:
                    vn0 = _get_vert(r1, zt_next, i, bi + 1)
                    vn1 = _get_vert(r1, zt_next, j, bi + 1)
                    fs_w = bm_local.faces.new((vn0, vn1, v_out_t[j], v_out_t[i]))
                    fs_w.material_index = m_side
                    fs_w.smooth = False
                    bfaces.append(fs_w)

            # Cutout radial bulkhead caps where active sector borders an inactive sector (-theta at i, +theta at j)
            if not act[(i - 1) % eff_segs]:
                for k in range(len(z_levels) - 1):
                    fc = bm_local.faces.new((v_in_z[k][i], v_out_z[k][i], v_out_z[k + 1][i], v_in_z[k + 1][i]))
                    fc.material_index = m_side
                    fc.smooth = False
                    bfaces.append(fc)
            if not act[j]:
                for k in range(len(z_levels) - 1):
                    fc = bm_local.faces.new((v_out_z[k][j], v_in_z[k][j], v_in_z[k + 1][j], v_out_z[k + 1][j]))
                    fc.material_index = m_side
                    fc.smooth = False
                    bfaces.append(fc)

        band_face_groups.append((b["zone_name"], bfaces))

    # Remove any isolated unused verts (from cutout sectors)
    unused = [v for v in bm_local.verts if not v.link_faces]
    if unused:
        bmesh.ops.delete(bm_local, geom=unused, context="VERTS")

    quadflow.ensure_all_islands_outward(bm_local)
    bm_local.normal_update()
    _v32_apply_box_uvs(bm_local, uv_lay, list(bm_local.faces), uv_scale=scl)

    # Copy into target bmesh preserving per-band zone tags
    dst_uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    vmap = {v: bm.verts.new(v.co) for v in bm_local.verts}
    fmap: dict[bmesh.types.BMFace, bmesh.types.BMFace] = {}
    all_created: list[bmesh.types.BMFace] = []
    for f in bm_local.faces:
        nf = bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        for lp_s, lp_d in zip(f.loops, nf.loops):
            lp_d[dst_uv].uv = lp_s[uv_lay].uv
        fmap[f] = nf
        all_created.append(nf)
    for zname, bfaces in band_face_groups:
        mapped = [fmap[f] for f in bfaces if f in fmap]
        if mapped and zname:
            quadflow.tag_faces_zone(bm, mapped, zname, zone_meta)
    bm_local.free()

    return {
        "faces": all_created,
        "segs": eff_segs,
        "ang_phase_rad": phase,
        "band_count": len(raw_bands),
        "shared_radii": sorted(set(round(r, 5) for r in shared_radii)),
    }


def add_anchored_radial_beam_bmesh(
    bm: bmesh.types.BMesh,
    *,
    angle_rad: float,
    r_in_host: float,
    r_out_host: float,
    z_ceiling: float,
    width: float = 0.14,
    depth: float = 0.16,
    embed_in: float = 0.025,
    embed_out: float = 0.025,
    embed_top: float = 0.010,
    outer_slope_rad: float = 0.0,
    inner_slope_rad: float = 0.0,
    chamfer: float = 0.008,
    center_xy: tuple[float, float] = (0.0, 0.0),
    mat_idx: int = 0,
    accent_strip_mat_idx: int | None = None,
    accent_strip_width: float = 0.0,
    zone_name: str = "ceiling_radial_beam",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build a chamfered pure-quad radial ceiling beam anchored >= 15 mm into BOTH host walls (v3.2).

    Enforces `embed_in >= 0.015 m`, `embed_out >= 0.015 m`, and `embed_top >= 0.005 m` so radial
    beams never terminate in mid-air before a sloped dome/window bulkhead or inner soffit drum!
    Optional `accent_strip_mat_idx` integrates a flush inlaid underside brass trim strip directly
    into the welded beam cross-section (ZERO coplanar Z-fighting, 100% pure quads).
    """
    e_in = float(embed_in)
    e_out = float(embed_out)
    e_top = float(embed_top)
    if e_in < 0.015 or e_out < 0.015:
        raise ValueError(
            f"add_anchored_radial_beam_bmesh requires embed_in >= 0.015 m and embed_out >= 0.015 m "
            f"(got embed_in={e_in:.4f}, embed_out={e_out:.4f}) to prevent floating radial beam ends!"
        )
    if e_top < 0.005:
        raise ValueError(
            f"add_anchored_radial_beam_bmesh requires embed_top >= 0.005 m (got {e_top:.4f}) to prevent ceiling gap!"
        )
    r_in = float(r_in_host)
    r_out = float(r_out_host)
    if r_out <= r_in + 0.05:
        raise ValueError(f"r_out_host ({r_out:.3f}) must exceed r_in_host ({r_in:.3f}) by > 0.05 m")

    w = max(0.02, float(width))
    d = max(0.02, float(depth))
    hw = 0.5 * w
    ch = max(0.001, min(float(chamfer), 0.25 * min(w, d)))
    zc = float(z_ceiling)
    z_bot = zc - d
    z_top = zc + e_top
    cx, cy = float(center_xy[0]), float(center_xy[1])
    ang = float(angle_rad)
    u_rad = Vector((math.cos(ang), math.sin(ang), 0.0))
    u_tan = Vector((-math.sin(ang), math.cos(ang), 0.0))

    r_start = max(0.02, r_in - e_in)
    r_end = r_out + e_out
    span_r = r_end - r_start
    n_span = max(1, int(math.ceil(span_r / 1.50)))

    use_accent = (accent_strip_mat_idx is not None) and (float(accent_strip_width) > 0.002)
    ha = min(hw - ch - 0.003, 0.5 * float(accent_strip_width)) if use_accent else 0.0
    if ha < 0.002:
        use_accent = False

    # Build symmetric chamfered cross-section `(t_off, z_val)` so both end caps are exact pure quads!
    if use_accent:
        # 12-point profile with symmetric bottom accent inlay + matching top splits -> 5-quad end caps
        prof = [
            (-hw + ch, z_bot),      # 0
            (-ha, z_bot),           # 1 (accent strip starts)
            (ha, z_bot),            # 2 (accent strip ends)
            (hw - ch, z_bot),       # 3
            (hw, z_bot + ch),       # 4
            (hw, z_top - ch),       # 5
            (hw - ch, z_top),       # 6
            (ha, z_top),            # 7
            (-ha, z_top),           # 8
            (-hw + ch, z_top),      # 9
            (-hw, z_top - ch),      # 10
            (-hw, z_bot + ch),      # 11
        ]
        accent_edge_idx = 1
        cap_quads = (
            (11, 0, 1, 10),
            (10, 1, 8, 9),
            (1, 2, 7, 8),
            (2, 3, 6, 7),
            (3, 4, 5, 6),
        )
    else:
        # 8-point chamfered octagon -> 3-quad end caps
        prof = [
            (-hw + ch, z_bot),      # 0
            (hw - ch, z_bot),       # 1
            (hw, z_bot + ch),       # 2
            (hw, z_top - ch),       # 3
            (hw - ch, z_top),       # 4
            (-hw + ch, z_top),      # 5
            (-hw, z_top - ch),      # 6
            (-hw, z_bot + ch),      # 7
        ]
        accent_edge_idx = -1
        cap_quads = (
            (7, 0, 1, 2),
            (6, 7, 2, 3),
            (5, 6, 3, 4),
        )

    tan_in = math.tan(max(-1.05, min(1.05, float(inner_slope_rad))))
    tan_out = math.tan(max(-1.05, min(1.05, float(outer_slope_rad))))
    n_p = len(prof)
    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")

    rings_v: list[list[bmesh.types.BMVert]] = []
    for si in range(n_span + 1):
        t_s = si / float(n_span)
        r_base = r_start + t_s * span_r
        slope_t = tan_in * (1.0 - t_s) + tan_out * t_s
        rg: list[bmesh.types.BMVert] = []
        for t_off, z_v in prof:
            r_v = r_base + (z_v - zc) * slope_t
            pt = Vector((cx, cy, z_v)) + u_rad * r_v + u_tan * t_off
            rg.append(bm_local.verts.new(pt))
        rings_v.append(rg)

    for si in range(n_span):
        ra, rb = rings_v[si], rings_v[si + 1]
        for k in range(n_p):
            kn = (k + 1) % n_p
            f = bm_local.faces.new((ra[k], rb[k], rb[kn], ra[kn]))
            f.material_index = int(accent_strip_mat_idx) if (use_accent and k == accent_edge_idx) else int(mat_idx)
            f.smooth = False

    # Pure-quad inner & outer end caps
    for q in cap_quads:
        f_in = bm_local.faces.new([rings_v[0][idx] for idx in reversed(q)])
        f_in.material_index = int(mat_idx)
        f_in.smooth = False
        f_out = bm_local.faces.new([rings_v[-1][idx] for idx in q])
        f_out.material_index = int(mat_idx)
        f_out.smooth = False

    bm_local.normal_update()
    _v32_apply_box_uvs(bm_local, uv_lay, list(bm_local.faces), uv_scale=1.0)
    created = _v32_copy_local_bmesh_into(bm, bm_local, zone_name=zone_name, zone_meta=zone_meta)
    bm_local.free()

    return {
        "faces": created,
        "r_start": r_start,
        "r_end": r_end,
        "z_bot": z_bot,
        "z_top": z_top,
        "angle_rad": ang,
    }


def _v32_densify_rail_polyline(
    pts: list[Vector],
    max_chord_m: float,
    closed_loop: bool,
) -> list[Vector]:
    """Subdivide rail polyline segments exceeding `max_chord_m`, using smooth Catmull-Rom on curved arcs."""
    n = len(pts)
    if n < 2:
        return list(pts)
    mc = max(0.02, float(max_chord_m))
    out: list[Vector] = []
    seg_count = n if closed_loop else (n - 1)

    for i in range(seg_count):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        seg_len = float((p2 - p1).length)
        steps = max(1, int(math.ceil(seg_len / mc)))
        if steps == 1:
            out.append(p1.copy())
            continue

        # Check local curvature to decide smooth Catmull-Rom vs crisp linear (flight/landing)
        if closed_loop:
            p0 = pts[(i - 1) % n]
            p3 = pts[(i + 2) % n]
            has_nbrs = True
        elif 0 < i and (i + 2) < n:
            p0 = pts[i - 1]
            p3 = pts[i + 2]
            has_nbrs = True
        else:
            p0, p3, has_nbrs = p1, p2, False

        use_smooth = False
        if has_nbrs:
            d0 = (p1 - p0)
            d1 = (p2 - p1)
            d2 = (p3 - p2)
            if d0.length > 1e-5 and d1.length > 1e-5 and d2.length > 1e-5:
                c_a = float(d0.normalized().dot(d1.normalized()))
                c_b = float(d1.normalized().dot(d2.normalized()))
                # Smoothly curve gentle arcs (5..45 deg bends), keep dead-straight or sharp miter corners linear
                if (0.70 <= c_a <= 0.9995) and (0.70 <= c_b <= 0.9995):
                    use_smooth = True

        for s in range(steps):
            t = s / float(steps)
            if use_smooth:
                t2 = t * t
                t3 = t2 * t
                pt = 0.5 * (
                    (2.0 * p1)
                    + (-p0 + p2) * t
                    + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                    + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
                )
            else:
                pt = p1.lerp(p2, t)
            out.append(pt)

    if not closed_loop:
        out.append(pts[-1].copy())
    return out


def _v32_project_xy_onto_polyline(
    px: float,
    py: float,
    pts: list[Vector],
    closed_loop: bool,
) -> tuple[Vector, Vector, float]:
    """Return `(snapped_3d_on_rail, unit_3d_tangent, arc_s)` closest in XY to `(px, py)`."""
    n = len(pts)
    seg_count = n if closed_loop else (n - 1)
    best_d2 = float("inf")
    best_pt = pts[0].copy()
    best_tan = Vector((1.0, 0.0, 0.0))
    best_s = 0.0
    acc_s = 0.0

    for i in range(seg_count):
        a = pts[i]
        b = pts[(i + 1) % n]
        dx = float(b.x - a.x)
        dy = float(b.y - a.y)
        l2 = dx * dx + dy * dy
        seg_len = float((b - a).length)
        if l2 < 1e-12:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((px - float(a.x)) * dx + (py - float(a.y)) * dy) / l2))
        q = a.lerp(b, t)
        d2 = (float(q.x) - px) ** 2 + (float(q.y) - py) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_pt = q
            tv = b - a
            best_tan = tv.normalized() if tv.length > 1e-8 else Vector((1.0, 0.0, 0.0))
            best_s = acc_s + t * seg_len
        acc_s += seg_len

    return best_pt, best_tan, best_s


def _v32_sweep_rmf_tube_bmesh(
    bm: bmesh.types.BMesh,
    pts: list[Vector],
    radius: float,
    tube_segs: int,
    *,
    closed_loop: bool = False,
    end_cap_mode: str = "hemisphere_fillet",
    mat_idx: int = 0,
    smooth: bool = True,
) -> list[bmesh.types.BMFace]:
    """Sweep a smooth zero-twist Rotation-Minimizing Frame (Bishop) circular tube with Coons/domed caps."""
    n = len(pts)
    if n < 2:
        return []
    r = max(0.002, float(radius))
    ns = max(8, int(tube_segs))
    if ns % 2 == 1:
        ns += 1

    # Compute smooth tangents at every point
    tans: list[Vector] = []
    for i in range(n):
        if closed_loop:
            d = pts[(i + 1) % n] - pts[(i - 1) % n]
        elif i == 0:
            d = pts[1] - pts[0]
        elif i == n - 1:
            d = pts[-1] - pts[-2]
        else:
            d1 = (pts[i] - pts[i - 1])
            d2 = (pts[i + 1] - pts[i])
            d = (d1.normalized() if d1.length > 1e-8 else Vector()) + (d2.normalized() if d2.length > 1e-8 else Vector())
        tans.append(d.normalized() if d.length > 1e-8 else Vector((1.0, 0.0, 0.0)))

    # Double-reflection parallel transport (RMF)
    up_ref = Vector((0.0, 0.0, 1.0)) if abs(tans[0].z) < 0.92 else Vector((1.0, 0.0, 0.0))
    u0 = (up_ref - tans[0] * float(up_ref.dot(tans[0]))).normalized()
    frames: list[tuple[Vector, Vector]] = [(u0, tans[0].cross(u0).normalized())]

    for i in range(1, n):
        t_prev = tans[i - 1]
        t_cur = tans[i]
        u_prev = frames[-1][0]
        q_rot = t_prev.rotation_difference(t_cur)
        u_cur = q_rot @ u_prev
        u_cur = u_cur - t_cur * float(u_cur.dot(t_cur))
        u_cur = u_cur.normalized() if u_cur.length > 1e-8 else u_prev
        v_cur = t_cur.cross(u_cur).normalized()
        frames.append((u_cur, v_cur))

    # Distribute any closure twist evenly around closed loops
    twist_step = 0.0
    if closed_loop and n >= 3:
        q_cl = tans[-1].rotation_difference(tans[0])
        u_end = q_cl @ frames[-1][0]
        u_end = (u_end - tans[0] * float(u_end.dot(tans[0]))).normalized()
        ang_err = math.atan2(float(u_end.dot(frames[0][1])), float(u_end.dot(frames[0][0])))
        twist_step = -ang_err / float(n)

    rings: list[list[bmesh.types.BMVert]] = []
    for i in range(n):
        u_ax, v_ax = frames[i]
        tw = twist_step * i
        ctw, stw = math.cos(tw), math.sin(tw)
        u_rot = u_ax * ctw + v_ax * stw
        v_rot = -u_ax * stw + v_ax * ctw
        rg = []
        for k in range(ns):
            a = math.tau * k / float(ns)
            pt = pts[i] + (u_rot * math.cos(a) + v_rot * math.sin(a)) * r
            rg.append(bm.verts.new(pt))
        rings.append(rg)

    faces: list[bmesh.types.BMFace] = []
    seg_cnt = n if closed_loop else (n - 1)
    for i in range(seg_cnt):
        ra = rings[i]
        rb = rings[(i + 1) % n]
        for k in range(ns):
            kn = (k + 1) % ns
            f = bm.faces.new((ra[k], rb[k], rb[kn], ra[kn]))
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            faces.append(f)

    if not closed_loop:
        mode = str(end_cap_mode or "hemisphere_fillet").strip().lower()
        for is_end in (False, True):
            idx = (n - 1) if is_end else 0
            t_out = tans[idx] if is_end else -tans[idx]
            u_ax, v_ax = frames[idx]
            prev_rg = rings[idx]
            if mode == "hemisphere_fillet":
                # 3 smooth domed fillet rings + pure-quad Coons pole-free end cap!
                for phi_deg in (30.0, 60.0):
                    phi = math.radians(phi_deg)
                    r_d = r * math.cos(phi)
                    z_d = r * math.sin(phi)
                    next_rg = []
                    for k in range(ns):
                        a = math.tau * k / float(ns)
                        pt = pts[idx] + t_out * z_d + (u_ax * math.cos(a) + v_ax * math.sin(a)) * r_d
                        next_rg.append(bm.verts.new(pt))
                    for k in range(ns):
                        kn = (k + 1) % ns
                        if is_end:
                            f = bm.faces.new((prev_rg[k], next_rg[k], next_rg[kn], prev_rg[kn]))
                        else:
                            f = bm.faces.new((next_rg[k], prev_rg[k], prev_rg[kn], next_rg[kn]))
                        f.material_index = int(mat_idx)
                        f.smooth = True
                        faces.append(f)
                    prev_rg = next_rg
                cap = quadflow.cap_ring_coons_quad(
                    bm, prev_rg, dome_h=r * 0.14, flip_winding=(not is_end), mat_idx=int(mat_idx), smooth=True
                )
            else:
                cap = quadflow.cap_ring_coons_quad(
                    bm, prev_rg, flip_winding=(not is_end), mat_idx=int(mat_idx), smooth=False
                )
            faces.extend(cap.get("faces", ()))

    return faces


def _v32_add_lathed_axis_solid(
    bm: bmesh.types.BMesh,
    center_xy: tuple[float, float],
    rz_profile: list[tuple[float, float, int]],
    segs: int,
    *,
    smooth: bool = True,
) -> list[bmesh.types.BMFace]:
    """Build a vertical pure-quad lathed solid with Coons top/bottom caps."""
    ns = max(8, int(segs))
    if ns % 2 == 1:
        ns += 1
    cx, cy = float(center_xy[0]), float(center_xy[1])
    rings: list[list[bmesh.types.BMVert]] = []
    for r_v, z_v, _mi in rz_profile:
        rg = []
        for k in range(ns):
            a = math.tau * k / float(ns)
            rg.append(bm.verts.new((cx + float(r_v) * math.cos(a), cy + float(r_v) * math.sin(a), float(z_v))))
        rings.append(rg)

    faces: list[bmesh.types.BMFace] = []
    for si in range(len(rings) - 1):
        ra, rb = rings[si], rings[si + 1]
        mi = int(rz_profile[si][2])
        for k in range(ns):
            kn = (k + 1) % ns
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mi
            f.smooth = bool(smooth)
            faces.append(f)
    cap_b = quadflow.cap_ring_coons_quad(bm, rings[0], flip_winding=True, mat_idx=int(rz_profile[0][2]), smooth=False)
    cap_t = quadflow.cap_ring_coons_quad(bm, rings[-1], flip_winding=False, mat_idx=int(rz_profile[-1][2]), smooth=False)
    faces.extend(cap_b.get("faces", ()))
    faces.extend(cap_t.get("faces", ()))
    return faces


def add_continuous_balustrade_bmesh(
    bm_metal: bmesh.types.BMesh,
    *,
    rail_path_pts: list[tuple[float, float, float]],
    post_positions: list[tuple[float, float, float]],
    bm_glass: bmesh.types.BMesh | None = None,
    rail_radius: float = 0.024,
    tube_segs: int = 24,
    max_chord_m: float = 0.12,
    closed_loop: bool = False,
    end_cap_mode: str = "hemisphere_fillet",
    post_radius: float = 0.020,
    saddle_neck_height: float = 0.032,
    saddle_neck_radius: float = 0.011,
    min_post_spacing_m: float = 0.35,
    base_flange_radius: float = 0.038,
    base_flange_height: float = 0.016,
    curb_bounds: dict[str, Any] | None = None,
    glass_thickness: float = 0.015,
    glass_bottom_offset: float = 0.035,
    glass_top_clearance: float = 0.085,
    mat_metal_idx: int = 0,
    mat_accent_idx: int | None = None,
    mat_glass_idx: int = 0,
    zone_name: str = "balustrade",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build a continuous smooth RMF handrail balustrade with centered saddle-neck posts & glass (v3.2).

    Enforces architectural realism matching `ref_05` 1:1:
      - `tube_segs >= 20` (default `24`) and densified arc chords `<= max_chord_m` (`0.12 m`).
      - Pairwise post spacing `>= min_post_spacing_m` (raises `ValueError` on duplicate corner posts!).
      - Snaps EVERY post XY strictly onto the nearest `rail_path_pts` centerline (`0.000 mm` lateral
        offset!), verifying `base_flange_radius` fits inside `curb_bounds` if supplied.
      - Builds turned base escutcheon + cylindrical post + domed cap shoulder + centered vertical
        saddle-neck stem + tangent-oriented curved U-saddle cradle hugging the rail underside (ZERO
        exposed off-center post caps!).
      - Optionally generates laminated glass infill panels on `bm_glass` + stainless D-clamp brackets.
    """
    if len(rail_path_pts) < 2:
        raise ValueError("add_continuous_balustrade_bmesh requires at least 2 rail_path_pts")
    t_segs = int(tube_segs)
    if t_segs < 20:
        raise ValueError(
            f"add_continuous_balustrade_bmesh requires tube_segs >= 20 for smooth cylindrical rails (got {t_segs})"
        )
    if t_segs % 2 == 1:
        t_segs += 1
    r_rail = max(0.010, float(rail_radius))
    r_post = max(0.010, float(post_radius))
    h_neck = max(0.016, float(saddle_neck_height))
    r_neck = max(0.006, min(r_post * 0.72, float(saddle_neck_radius)))
    r_flange = max(r_post + 0.006, float(base_flange_radius))
    h_flange = max(0.008, float(base_flange_height))
    min_sp = max(0.20, float(min_post_spacing_m))
    m_acc = int(mat_metal_idx if mat_accent_idx is None else mat_accent_idx)

    raw_rail = [Vector((float(p[0]), float(p[1]), float(p[2]))) for p in rail_path_pts]
    dense_rail = _v32_densify_rail_polyline(raw_rail, max_chord_m=max_chord_m, closed_loop=closed_loop)

    # Snap every post XY strictly onto the rail centerline and validate spacing & curb containment!
    snapped_posts: list[dict[str, Any]] = []
    for idx, pp in enumerate(post_positions or ()):
        px, py, z_fl = float(pp[0]), float(pp[1]), float(pp[2])
        q_rail, t_rail, arc_s = _v32_project_xy_onto_polyline(px, py, dense_rail, closed_loop=closed_loop)
        sx, sy, z_rail = float(q_rail.x), float(q_rail.y), float(q_rail.z)
        if z_rail <= z_fl + r_rail + h_neck + h_flange + 0.05:
            raise ValueError(
                f"Balustrade post #{idx} height too short: z_rail={z_rail:.3f}m vs z_floor={z_fl:.3f}m"
            )
        if curb_bounds is not None:
            if "r_in" in curb_bounds and "r_out" in curb_bounds:
                ccx, ccy = curb_bounds.get("center_xy", (0.0, 0.0))
                rp = math.hypot(sx - float(ccx), sy - float(ccy))
                if rp - r_flange < float(curb_bounds["r_in"]) - 0.0005 or rp + r_flange > float(curb_bounds["r_out"]) + 0.0005:
                    raise ValueError(
                        f"Balustrade post #{idx} base flange (r={rp:.4f}m +/- {r_flange:.4f}m) "
                        f"overhangs curb_bounds [{curb_bounds['r_in']:.4f}, {curb_bounds['r_out']:.4f}]m!"
                    )
            elif all(k in curb_bounds for k in ("x_min", "x_max", "y_min", "y_max")):
                if (
                    sx - r_flange < float(curb_bounds["x_min"]) - 0.0005
                    or sx + r_flange > float(curb_bounds["x_max"]) + 0.0005
                    or sy - r_flange < float(curb_bounds["y_min"]) - 0.0005
                    or sy + r_flange > float(curb_bounds["y_max"]) + 0.0005
                ):
                    raise ValueError(f"Balustrade post #{idx} base flange overhangs rectangular curb_bounds!")
        snapped_posts.append({
            "idx": idx,
            "x": sx,
            "y": sy,
            "z_floor": z_fl,
            "z_rail": z_rail,
            "tan": t_rail,
            "s": arc_s,
        })

    # Hard duplicate / crowded post guard (catches Screenshot #2/#3 duplicate corner posts!)
    for i in range(len(snapped_posts)):
        for j in range(i + 1, len(snapped_posts)):
            d_xy = math.hypot(snapped_posts[i]["x"] - snapped_posts[j]["x"], snapped_posts[i]["y"] - snapped_posts[j]["y"])
            if d_xy < min_sp - 1e-5:
                raise ValueError(
                    f"Duplicate/crowded balustrade posts #{i} and #{j}: spacing={d_xy * 1000.0:.1f}mm "
                    f"< min_post_spacing={min_sp * 1000.0:.1f}mm — use ONE single shared corner newel post!"
                )

    bm_m = bmesh.new()
    uv_m = bm_m.loops.layers.uv.new("UVMap")

    # 1. Smooth continuous RMF handrail tube
    _v32_sweep_rmf_tube_bmesh(
        bm_m,
        dense_rail,
        radius=r_rail,
        tube_segs=t_segs,
        closed_loop=closed_loop,
        end_cap_mode=end_cap_mode,
        mat_idx=mat_metal_idx,
        smooth=True,
    )

    # 2. Turned cylindrical posts + base escutcheon + domed cap + centered saddle-neck + curved U-saddle
    p_segs = max(20, min(t_segs, 24))
    for sp in snapped_posts:
        sx, sy, z_fl, z_rl = sp["x"], sp["y"], sp["z_floor"], sp["z_rail"]
        z_saddle_bot = z_rl - r_rail - 0.004
        z_neck_bot = z_saddle_bot - h_neck
        z_cap_sh = z_neck_bot - 0.010

        # Unified lathed post + stepped base escutcheon + domed top cap + centered vertical saddle-neck stem!
        post_prof = [
            (r_flange, z_fl, m_acc),
            (r_flange, z_fl + h_flange * 0.65, m_acc),
            (r_flange * 0.88, z_fl + h_flange, m_acc),
            (r_post * 1.12, z_fl + h_flange + 0.006, mat_metal_idx),
            (r_post, z_fl + h_flange + 0.012, mat_metal_idx),
            (r_post, z_cap_sh, mat_metal_idx),
            (r_post * 0.86, z_cap_sh + 0.006, mat_metal_idx),
            (r_neck * 1.24, z_neck_bot, mat_metal_idx),
            (r_neck, z_neck_bot + 0.004, mat_metal_idx),
            (r_neck, z_saddle_bot + 0.002, mat_metal_idx),
        ]
        _v32_add_lathed_axis_solid(bm_m, (sx, sy), post_prof, segs=p_segs, smooth=True)

        # Curved U-saddle cradle hugging the underside of the rail centered strictly at `(sx, sy, z_rl)`
        t_dir = sp["tan"].normalized()
        up_w = Vector((0.0, 0.0, 1.0))
        side_dir = t_dir.cross(up_w)
        side_dir = side_dir.normalized() if side_dir.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        up_loc = side_dir.cross(t_dir).normalized()

        sad_len = max(0.056, r_post * 3.0)
        r_sad_in = r_rail - 0.0008
        r_sad_out = r_rail + 0.0048
        n_arc = 8
        ang_half = math.radians(52.0)
        # Build closed pure-quad curved U-saddle shell around lower rail arc
        ring_a: list[bmesh.types.BMVert] = []
        ring_b: list[bmesh.types.BMVert] = []
        c_rail = Vector((sx, sy, z_rl))
        for k in range(n_arc + 1):
            a = -ang_half + (2.0 * ang_half) * (k / float(n_arc))
            rad_v = -up_loc * math.cos(a) + side_dir * math.sin(a)
            p_in = c_rail + rad_v * r_sad_in
            ring_a.append(bm_m.verts.new(p_in - t_dir * (0.5 * sad_len)))
            ring_b.append(bm_m.verts.new(p_in + t_dir * (0.5 * sad_len)))
        for k in range(n_arc, -1, -1):
            a = -ang_half + (2.0 * ang_half) * (k / float(n_arc))
            rad_v = -up_loc * math.cos(a) + side_dir * math.sin(a)
            p_out = c_rail + rad_v * r_sad_out
            ring_a.append(bm_m.verts.new(p_out - t_dir * (0.5 * sad_len)))
            ring_b.append(bm_m.verts.new(p_out + t_dir * (0.5 * sad_len)))

        n_s = len(ring_a)
        for k in range(n_s):
            kn = (k + 1) % n_s
            f = bm_m.faces.new((ring_a[k], ring_b[k], ring_b[kn], ring_a[kn]))
            f.material_index = int(mat_metal_idx)
            f.smooth = True
        # Cap both U-saddle ends with pure quads pairing inner[k] <-> outer[n_arc - k]
        for k in range(n_arc):
            o0 = n_s - 1 - k
            o1 = n_s - 2 - k
            fa = bm_m.faces.new((ring_a[k], ring_a[k + 1], ring_a[o1], ring_a[o0]))
            fb = bm_m.faces.new((ring_b[k + 1], ring_b[k], ring_b[o0], ring_b[o1]))
            for fc in (fa, fb):
                fc.material_index = int(mat_metal_idx)
                fc.smooth = False

    # 3. Optional laminated glass panels (`bm_glass`) + machined stainless D-clamps (`bm_metal`)
    created_glass: list[bmesh.types.BMFace] = []
    if bm_glass is not None and len(snapped_posts) >= 2:
        ordered_posts = sorted(snapped_posts, key=lambda d: d["s"])
        bm_g = bmesh.new()
        uv_g = bm_g.loops.layers.uv.new("UVMap")
        g_half_t = 0.5 * max(0.006, float(glass_thickness))
        pair_count = len(ordered_posts) if closed_loop else (len(ordered_posts) - 1)
        total_rail_len = sum(
            float((dense_rail[(k + 1) % len(dense_rail)] - dense_rail[k]).length)
            for k in range(len(dense_rail) if closed_loop else len(dense_rail) - 1)
        )

        # Helper: sample rail point at arc distance s
        cum_s = [0.0]
        for k in range(len(dense_rail) - 1):
            cum_s.append(cum_s[-1] + float((dense_rail[k + 1] - dense_rail[k]).length))
        if closed_loop:
            cum_s.append(cum_s[-1] + float((dense_rail[0] - dense_rail[-1]).length))

        def _rail_at_s(s_val: float) -> tuple[Vector, Vector]:
            s_q = s_val % max(1e-6, total_rail_len) if closed_loop else max(0.0, min(total_rail_len, s_val))
            n_pts = len(dense_rail)
            for k in range(len(cum_s) - 1):
                if cum_s[k] <= s_q <= cum_s[k + 1] + 1e-6:
                    a = dense_rail[k % n_pts]
                    b = dense_rail[(k + 1) % n_pts]
                    span = max(1e-8, cum_s[k + 1] - cum_s[k])
                    t = max(0.0, min(1.0, (s_q - cum_s[k]) / span))
                    tv = b - a
                    return a.lerp(b, t), (tv.normalized() if tv.length > 1e-8 else Vector((1.0, 0.0, 0.0)))
            return dense_rail[-1].copy(), Vector((1.0, 0.0, 0.0))

        gap_post = r_post + 0.014
        for pi in range(pair_count):
            pa = ordered_posts[pi]
            pb = ordered_posts[(pi + 1) % len(ordered_posts)]
            sa = pa["s"]
            sb = pb["s"] if pb["s"] > sa else (pb["s"] + total_rail_len)
            span_ab = sb - sa
            if span_ab <= 2.0 * gap_post + 0.06:
                continue
            s0 = sa + gap_post
            s1 = sb - gap_post
            n_g = max(2, int(math.ceil((s1 - s0) / max(0.10, float(max_chord_m)))))
            zfl_a, zfl_b = pa["z_floor"], pb["z_floor"]

            g_rings: list[tuple[bmesh.types.BMVert, bmesh.types.BMVert, bmesh.types.BMVert, bmesh.types.BMVert]] = []
            for gi in range(n_g + 1):
                u = gi / float(n_g)
                sq = s0 + u * (s1 - s0)
                qr, tr = _rail_at_s(sq)
                side = tr.cross(Vector((0.0, 0.0, 1.0)))
                side = side.normalized() if side.length > 1e-6 else Vector((1.0, 0.0, 0.0))
                z_bot = (zfl_a + u * (zfl_b - zfl_a)) + float(glass_bottom_offset)
                z_top = float(qr.z) - r_rail - float(glass_top_clearance)
                if z_top <= z_bot + 0.05:
                    z_top = z_bot + 0.05
                c_xy = Vector((qr.x, qr.y, 0.0))
                v_bl = bm_g.verts.new(c_xy - side * g_half_t + Vector((0.0, 0.0, z_bot)))
                v_br = bm_g.verts.new(c_xy + side * g_half_t + Vector((0.0, 0.0, z_bot)))
                v_tr = bm_g.verts.new(c_xy + side * g_half_t + Vector((0.0, 0.0, z_top)))
                v_tl = bm_g.verts.new(c_xy - side * g_half_t + Vector((0.0, 0.0, z_top)))
                g_rings.append((v_bl, v_br, v_tr, v_tl))

            for gi in range(n_g):
                a0, a1, a2, a3 = g_rings[gi]
                b0, b1, b2, b3 = g_rings[gi + 1]
                for quad in (
                    (a0, b0, b3, a3),
                    (b1, a1, a2, b2),
                    (a3, b3, b2, a2),
                    (b0, a0, a1, b1),
                ):
                    fg = bm_g.faces.new(quad)
                    fg.material_index = int(mat_glass_idx)
                    fg.smooth = False
            for quad in (
                (g_rings[0][1], g_rings[0][0], g_rings[0][3], g_rings[0][2]),
                (g_rings[-1][0], g_rings[-1][1], g_rings[-1][2], g_rings[-1][3]),
            ):
                fg = bm_g.faces.new(quad)
                fg.material_index = int(mat_glass_idx)
                fg.smooth = False

            # Add 2 machined stainless D-clamp patch brackets per post-end bridging post shaft to glass!
            for is_start_end in (True, False):
                s_cl = s0 if is_start_end else s1
                u_cl = 0.0 if is_start_end else 1.0
                qr, tr = _rail_at_s(s_cl)
                t_into_glass = tr if is_start_end else -tr
                t_flat = Vector((t_into_glass.x, t_into_glass.y, 0.0))
                t_flat = t_flat.normalized() if t_flat.length > 1e-6 else Vector((1.0, 0.0, 0.0))
                side = Vector((-t_flat.y, t_flat.x, 0.0))
                z_gb = (zfl_a + u_cl * (zfl_b - zfl_a)) + float(glass_bottom_offset)
                z_gt = float(qr.z) - r_rail - float(glass_top_clearance)
                for frac in (0.22, 0.78):
                    zc = z_gb + frac * max(0.08, z_gt - z_gb)
                    # Clamp body spans from post surface (-0.018 along t_flat) onto glass (+0.026 along t_flat)
                    p_cen = Vector((qr.x, qr.y, zc)) + t_flat * 0.004
                    cl_len = 0.044
                    cl_thk = g_half_t * 2.0 + 0.012
                    cl_h = 0.042
                    ch_c = 0.004
                    # Clean beveled pure-quad D-clamp block
                    t0, t1 = -0.5 * cl_len, 0.5 * cl_len
                    s_half = 0.5 * cl_thk
                    h_half = 0.5 * cl_h
                    c_prof = [
                        (-s_half + ch_c, -h_half),
                        (s_half - ch_c, -h_half),
                        (s_half, -h_half + ch_c),
                        (s_half, h_half - ch_c),
                        (s_half - ch_c, h_half),
                        (-s_half + ch_c, h_half),
                        (-s_half, h_half - ch_c),
                        (-s_half, -h_half + ch_c),
                    ]
                    cr_a = [bm_m.verts.new(p_cen + t_flat * t0 + side * sv + Vector((0.0, 0.0, hv))) for sv, hv in c_prof]
                    cr_b = [bm_m.verts.new(p_cen + t_flat * t1 + side * sv + Vector((0.0, 0.0, hv))) for sv, hv in c_prof]
                    for ck in range(8):
                        ckn = (ck + 1) % 8
                        fc = bm_m.faces.new((cr_a[ck], cr_b[ck], cr_b[ckn], cr_a[ckn]))
                        fc.material_index = int(mat_metal_idx)
                        fc.smooth = False
                    for cq in ((7, 0, 1, 2), (6, 7, 2, 3), (5, 6, 3, 4)):
                        fa = bm_m.faces.new([cr_a[idx] for idx in reversed(cq)])
                        fb = bm_m.faces.new([cr_b[idx] for idx in cq])
                        for fc in (fa, fb):
                            fc.material_index = int(mat_metal_idx)
                            fc.smooth = False

        bm_g.normal_update()
        _v32_apply_box_uvs(bm_g, uv_g, list(bm_g.faces), uv_scale=1.0)
        created_glass = _v32_copy_local_bmesh_into(
            bm_glass, bm_g, zone_name=f"{zone_name}_glass", zone_meta=zone_meta
        )
        bm_g.free()

    bm_m.normal_update()
    _v32_apply_box_uvs(bm_m, uv_m, list(bm_m.faces), uv_scale=2.0)
    created_metal = _v32_copy_local_bmesh_into(bm_metal, bm_m, zone_name=zone_name, zone_meta=zone_meta)
    bm_m.free()

    return {
        "metal_faces": created_metal,
        "glass_faces": created_glass,
        "rail_point_count": len(dense_rail),
        "tube_segs": t_segs,
        "post_centers": [(p["x"], p["y"], p["z_floor"], p["z_rail"]) for p in snapped_posts],
    }


def add_flush_mounted_plaque_bmesh(
    bm: bmesh.types.BMesh,
    *,
    sill_center_xy: tuple[float, float] = (0.0, 0.0),
    angle_rad: float,
    r_sill_in: float,
    r_sill_out: float,
    z_sill_in: float,
    z_sill_out: float,
    width: float = 0.62,
    height: float = 0.145,
    thickness: float = 0.016,
    tilt_deg: float = 34.0,
    bottom_clearance_m: float = 0.006,
    edge_margin_m: float = 0.012,
    frame_border_m: float = 0.010,
    curved_to_sill: bool = True,
    curve_segs: int = 12,
    standoff_radius: float = 0.010,
    mat_frame_idx: int = 0,
    mat_face_idx: int = 1,
    mat_pedestal_idx: int = 0,
    zone_name: str = "sill_plaque",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build a sill-contained angled orientation/info plaque on twin rear brass standoff pedestals (v3.2).

    Mathematically guarantees ZERO cantilevered overhang beyond `[r_sill_in + edge_margin_m,
    r_sill_out - edge_margin_m]` (raises `ValueError` if footprint exceeds sill width!), sits flush
    at `bottom_clearance_m` (default `6 mm`) above the sill, curves concentrically along circular
    sills when `curved_to_sill=True`, and assigns right-reading (`det(J) > 0`) UV coordinates to
    the recessed graphic face plate.
    """
    r_in = float(r_sill_in)
    r_out = float(r_sill_out)
    sill_w = r_out - r_in
    if sill_w <= 0.04:
        raise ValueError(f"add_flush_mounted_plaque_bmesh: sill width too narrow ({sill_w:.4f}m)")

    w = max(0.08, float(width))
    h = max(0.04, float(height))
    thk = max(0.006, float(thickness))
    tilt = math.radians(max(5.0, min(80.0, float(tilt_deg))))
    clr_b = max(0.001, float(bottom_clearance_m))
    margin = max(0.002, float(edge_margin_m))
    border = max(0.004, min(0.25 * min(w, h), float(frame_border_m)))
    cx, cy = float(sill_center_xy[0]), float(sill_center_xy[1])
    ang0 = float(angle_rad)

    r_mid = 0.5 * (r_in + r_out)
    proj_r = h * math.cos(tilt) + thk * math.sin(tilt)
    sag = 0.0
    if not curved_to_sill and r_mid > 0.5 * w + 0.05:
        sag = r_mid - math.sqrt(max(1e-6, r_mid * r_mid - (0.5 * w) ** 2))
    req_r = proj_r + sag + 2.0 * margin
    if req_r > sill_w + 1e-5:
        raise ValueError(
            f"add_flush_mounted_plaque_bmesh: plaque radial footprint ({req_r * 1000.0:.1f}mm) "
            f"exceeds sill width ({sill_w * 1000.0:.1f}mm; overhang={(req_r - sill_w) * 1000.0:.1f}mm) — "
            f"reduce height/tilt or enable curved_to_sill=True!"
        )

    def _z_sill(r_val: float) -> float:
        t = (r_val - r_in) / max(1e-6, sill_w)
        return float(z_sill_in) + t * (float(z_sill_out) - float(z_sill_in))

    # Viewer stands inside (r < r_in) looking outward (+u_rad): bottom-front sits at smaller radius,
    # top-back leans outward toward window at larger radius!
    r_bot_front = r_mid - 0.5 * proj_r + 0.5 * sag
    z_bot_front = _z_sill(r_bot_front) + clr_b
    # Cross-section basis in (r, z): e_up goes along face from bottom to top, e_bk goes into thickness
    e_up_r, e_up_z = math.cos(tilt), math.sin(tilt)
    e_bk_r, e_bk_z = math.sin(tilt), -math.cos(tilt)

    # Shift anchor slightly up if back-bottom corner drops below sill slope
    r_bot_bk = r_bot_front + thk * e_bk_r
    z_bot_bk = z_bot_front + thk * e_bk_z
    min_bk_z = _z_sill(r_bot_bk) + 0.002
    if z_bot_bk < min_bk_z:
        z_bot_front += (min_bk_z - z_bot_bk)

    ch = min(0.003, thk * 0.22, border * 0.35)
    # 8-point chamfered plaque section in (u_height, v_depth) with border-graphic-border front -> 3 pure-quad end caps
    sec_uv = [
        (0.0, ch),                  # 0 front-bottom chamfer
        (border, 0.0),              # 1 graphic face bottom
        (h - border, 0.0),          # 2 graphic face top
        (h, ch),                    # 3 front-top chamfer
        (h, thk - ch),              # 4 back-top chamfer
        (h - border, thk),          # 5 back-upper
        (border, thk),              # 6 back-lower
        (0.0, thk - ch),            # 7 back-bottom chamfer
    ]
    cap_quads = (
        (0, 1, 6, 7),
        (1, 2, 5, 6),
        (2, 3, 4, 5),
    )

    n_seg = max(4, int(curve_segs)) if curved_to_sill else 4
    d_ang_tot = w / max(0.25, r_mid)
    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")

    rings: list[list[bmesh.types.BMVert]] = []
    u_fracs: list[float] = []
    # Station spacing includes crisp left/right border columns so the graphic face sits cleanly inside border!
    b_frac = min(0.18, border / max(0.04, w))
    u_stations = [0.0, b_frac]
    n_inner = max(2, n_seg - 2)
    for k in range(1, n_inner):
        u_stations.append(b_frac + (1.0 - 2.0 * b_frac) * (k / float(n_inner)))
    u_stations.extend([1.0 - b_frac, 1.0])

    for uf in u_stations:
        u_fracs.append(uf)
        s_off = (uf - 0.5) * w
        rg: list[bmesh.types.BMVert] = []
        if curved_to_sill:
            # Viewer looking outward (+u_rad): viewer's LEFT is +angle (CCW), viewer's RIGHT is -angle (CW)
            # so u=0 (left of text) -> ang0 + 0.5*d_ang_tot, u=1 (right of text) -> ang0 - 0.5*d_ang_tot!
            a_st = ang0 + (0.5 - uf) * d_ang_tot
            ca, sa = math.cos(a_st), math.sin(a_st)
            for hu, vd in sec_uv:
                rv = r_bot_front + hu * e_up_r + vd * e_bk_r
                zv = z_bot_front + hu * e_up_z + vd * e_bk_z
                rg.append(bm_local.verts.new((cx + rv * ca, cy + rv * sa, zv)))
        else:
            u_rad = Vector((math.cos(ang0), math.sin(ang0), 0.0))
            u_right = Vector((math.sin(ang0), -math.cos(ang0), 0.0))
            for hu, vd in sec_uv:
                rv = r_bot_front + hu * e_up_r + vd * e_bk_r
                zv = z_bot_front + hu * e_up_z + vd * e_bk_z
                pt = Vector((cx, cy, zv)) + u_rad * rv + u_right * s_off
                rg.append(bm_local.verts.new(pt))
        rings.append(rg)

    face_graphic_list: list[tuple[bmesh.types.BMFace, float, float]] = []
    for si in range(len(rings) - 1):
        ra, rb = rings[si], rings[si + 1]
        is_inner_col = (0 < si < len(rings) - 2)
        for k in range(8):
            kn = (k + 1) % 8
            f = bm_local.faces.new((ra[k], rb[k], rb[kn], ra[kn]))
            is_graphic = is_inner_col and (k == 1)
            f.material_index = int(mat_face_idx if is_graphic else mat_frame_idx)
            f.smooth = False
            if is_graphic:
                u0 = (u_fracs[si] - b_frac) / max(1e-5, 1.0 - 2.0 * b_frac)
                u1 = (u_fracs[si + 1] - b_frac) / max(1e-5, 1.0 - 2.0 * b_frac)
                face_graphic_list.append((f, u0, u1))

    for cq in cap_quads:
        fl = bm_local.faces.new([rings[0][idx] for idx in reversed(cq)])
        fr = bm_local.faces.new([rings[-1][idx] for idx in cq])
        for fc in (fl, fr):
            fc.material_index = int(mat_frame_idx)
            fc.smooth = False

    # Twin rear machined brass standoff pedestals seated 4 mm INTO sill and embedded 5 mm INTO plaque back!
    r_ped_rad = max(0.005, float(standoff_radius))
    r_wash = min(r_ped_rad * 1.75, max(r_ped_rad + 0.003, 0.25 * sill_w))
    h_ped_u = 0.62 * h
    r_ped = r_bot_front + h_ped_u * e_up_r + (thk - 0.004) * e_bk_r
    r_ped = max(r_in + r_wash + 0.002, min(r_out - r_wash - 0.002, r_ped))
    z_ped_top = z_bot_front + h_ped_u * e_up_z + (thk - 0.005) * e_bk_z
    z_ped_bot = _z_sill(r_ped) - 0.004
    if z_ped_top > z_ped_bot + 0.010:
        for side_sgn in (-1.0, 1.0):
            if curved_to_sill:
                a_p = ang0 + side_sgn * 0.34 * d_ang_tot
                px, py = cx + r_ped * math.cos(a_p), cy + r_ped * math.sin(a_p)
            else:
                u_rad = Vector((math.cos(ang0), math.sin(ang0), 0.0))
                u_right = Vector((math.sin(ang0), -math.cos(ang0), 0.0))
                pp = Vector((cx, cy, 0.0)) + u_rad * r_ped + u_right * (side_sgn * 0.34 * w)
                px, py = float(pp.x), float(pp.y)
            ped_prof = [
                (r_wash, z_ped_bot, int(mat_pedestal_idx)),
                (r_wash, z_ped_bot + 0.008, int(mat_pedestal_idx)),
                (r_ped_rad * 1.15, z_ped_bot + 0.011, int(mat_pedestal_idx)),
                (r_ped_rad, z_ped_bot + 0.014, int(mat_pedestal_idx)),
                (r_ped_rad, z_ped_top, int(mat_pedestal_idx)),
            ]
            _v32_add_lathed_axis_solid(bm_local, (px, py), ped_prof, segs=16, smooth=True)

    quadflow.ensure_all_islands_outward(bm_local)
    bm_local.normal_update()
    _v32_apply_box_uvs(bm_local, uv_lay, list(bm_local.faces), uv_scale=2.0)

    # Set guaranteed right-reading (`det(J) > 0`) UV coordinates on graphic face quads!
    for fg, u0, u1 in face_graphic_list:
        nrm = fg.normal.normalized() if fg.normal.length > 1e-6 else Vector((0.0, -1.0, 0.0))
        up_w = Vector((0.0, 0.0, 1.0))
        right_v = up_w.cross(nrm)
        right_v = right_v.normalized() if right_v.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        up_v = nrm.cross(right_v).normalized()
        pts_l = [lp.vert.co for lp in fg.loops]
        rs = [float(p.dot(right_v)) for p in pts_l]
        us = [float(p.dot(up_v)) for p in pts_l]
        r_lo, r_hi = min(rs), max(rs)
        u_lo, u_hi = min(us), max(us)
        for lp, rv_l, uv_l in zip(fg.loops, rs, us):
            fu = (rv_l - r_lo) / max(1e-6, r_hi - r_lo)
            fv = (uv_l - u_lo) / max(1e-6, u_hi - u_lo)
            lp[uv_lay].uv = (
                0.02 + 0.96 * (u0 + fu * (u1 - u0)),
                0.02 + 0.96 * fv,
            )

    created = _v32_copy_local_bmesh_into(bm, bm_local, zone_name=zone_name, zone_meta=zone_meta)
    bm_local.free()

    return {
        "faces": created,
        "r_min_used": r_bot_front,
        "r_max_used": r_bot_front + proj_r,
        "sill_r_in": r_in,
        "sill_r_out": r_out,
        "z_bot": z_bot_front,
    }


def add_sloped_mullion_plinth_bmesh(
    bm: bmesh.types.BMesh,
    *,
    center_xy: tuple[float, float] = (0.0, 0.0),
    angle_rad: float,
    r_sill_in: float,
    r_sill_out: float,
    z_sill_top: float,
    mullion_width: float = 0.12,
    mullion_depth: float = 0.14,
    slope_rad: float = 0.0,
    plinth_height: float = 0.045,
    embed_down: float = 0.006,
    louver_arc_span_rad: float = 0.0,
    louver_pitch: float = 0.014,
    baffle_depth: float = 0.018,
    mat_plinth_idx: int = 0,
    mat_louver_idx: int = 1,
    mat_baffle_idx: int = 2,
    zone_name: str = "mullion_plinth",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build a flush horizontal mitered mullion plinth shoe + optional shallow baffled sill grille (v3.2).

    Seats tilted structural window mullions cleanly onto horizontal window sills with ZERO oblique
    triangular air gaps (`embed_down >= 4 mm` below `z_sill_top`) and zero overhanging plinth corners.
    When `louver_arc_span_rad > 0`, adds a flush stainless sill ventilation grille backed by a solid
    recessed plenum baffle strictly `<= 25 mm` below the sill surface (ZERO open unbaffled trenches!).
    """
    r_in = float(r_sill_in)
    r_out = float(r_sill_out)
    sill_w = r_out - r_in
    if sill_w <= 0.04:
        raise ValueError(f"add_sloped_mullion_plinth_bmesh: sill width too narrow ({sill_w:.4f}m)")

    cx, cy = float(center_xy[0]), float(center_xy[1])
    ang = float(angle_rad)
    z_sill = float(z_sill_top)
    ed = max(0.004, float(embed_down))
    ph = max(0.015, float(plinth_height))
    mw = max(0.03, float(mullion_width))
    md = min(sill_w - 0.008, max(0.03, float(mullion_depth)))
    r_mid = 0.5 * (r_in + r_out)
    r0 = max(r_in + 0.004, r_mid - 0.5 * md)
    r1 = min(r_out - 0.004, r_mid + 0.5 * md)
    u_rad = Vector((math.cos(ang), math.sin(ang), 0.0))
    u_tan = Vector((-math.sin(ang), math.cos(ang), 0.0))

    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")

    # 1. Stepped beveled plinth shoe seated dead-flat at `z_sill - ed` up to sloped top socket!
    tan_s = math.tan(max(-0.85, min(0.85, float(slope_rad))))
    hw_bot = 0.5 * mw + 0.010
    hw_top = 0.5 * mw
    ch = min(0.005, 0.20 * min(mw, md))

    def _oct_ring(r_lo: float, r_hi: float, hw_l: float, z_lvl: float, apply_slope: bool) -> list[bmesh.types.BMVert]:
        pts_rt = [
            (r_lo + ch, -hw_l),
            (r_hi - ch, -hw_l),
            (r_hi, -hw_l + ch),
            (r_hi, hw_l - ch),
            (r_hi - ch, hw_l),
            (r_lo + ch, hw_l),
            (r_lo, hw_l - ch),
            (r_lo, -hw_l + ch),
        ]
        res = []
        for rv, tv in pts_rt:
            r_shift = (z_lvl - z_sill) * tan_s if apply_slope else 0.0
            rv_c = max(r_in + 0.002, min(r_out - 0.002, rv + r_shift))
            res.append(bm_local.verts.new(Vector((cx, cy, z_lvl)) + u_rad * rv_c + u_tan * tv))
        return res

    shoe_rings = [
        _oct_ring(r0, r1, hw_bot, z_sill - ed, False),
        _oct_ring(r0, r1, hw_bot, z_sill + ph * 0.45, False),
        _oct_ring(r0 + 0.006, r1 - 0.006, hw_top, z_sill + ph * 0.65, True),
        _oct_ring(r0 + 0.006, r1 - 0.006, hw_top, z_sill + ph, True),
    ]
    for si in range(len(shoe_rings) - 1):
        ra, rb = shoe_rings[si], shoe_rings[si + 1]
        for k in range(8):
            kn = (k + 1) % 8
            f = bm_local.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = int(mat_plinth_idx)
            f.smooth = False
    for cq in ((7, 0, 1, 2), (6, 7, 2, 3), (5, 6, 3, 4)):
        fb = bm_local.faces.new([shoe_rings[0][idx] for idx in reversed(cq)])
        ft = bm_local.faces.new([shoe_rings[-1][idx] for idx in cq])
        for fc in (fb, ft):
            fc.material_index = int(mat_plinth_idx)
            fc.smooth = False

    # 2. Optional flush recessed baffled sill ventilation grille (`baffle_depth <= 0.022 m`)
    louver_count = 0
    if float(louver_arc_span_rad) > 1e-4:
        span_a = float(louver_arc_span_rad)
        b_dep = max(0.008, min(0.022, float(baffle_depth)))
        rg_in = r_in + 0.025
        rg_out = r_out - 0.025
        if rg_out > rg_in + 0.03:
            arc_segs = max(4, int(math.ceil(abs(span_a) * r_mid / 0.12)))
            a0 = ang - 0.5 * span_a
            a1 = ang + 0.5 * span_a
            # Solid dark plenum baffle floor strictly `b_dep <= 22 mm` below sill surface
            baf_prof = [
                (rg_in, z_sill - b_dep - 0.006),
                (rg_out, z_sill - b_dep - 0.006),
                (rg_out, z_sill - b_dep),
                (rg_in, z_sill - b_dep),
            ]
            add_swept_profile_arc_bmesh(
                bm_local,
                baf_prof,
                a0,
                a1,
                arc_segs,
                center_xy=(cx, cy),
                mat_idx=int(mat_baffle_idx),
                cap_ends=True,
                closed=False,
                smooth=False,
            )
            # Fine concentric stainless louver bars flush with `z_sill`
            pitch = max(0.008, float(louver_pitch))
            bar_w = min(0.004, pitch * 0.38)
            bar_h = min(b_dep * 0.75, 0.010)
            r_cur = rg_in + 0.5 * pitch
            while r_cur < rg_out - 0.5 * pitch:
                bar_prof = [
                    (r_cur - 0.5 * bar_w, z_sill - bar_h),
                    (r_cur + 0.5 * bar_w, z_sill - bar_h),
                    (r_cur + 0.5 * bar_w, z_sill),
                    (r_cur - 0.5 * bar_w, z_sill),
                ]
                add_swept_profile_arc_bmesh(
                    bm_local,
                    bar_prof,
                    a0,
                    a1,
                    arc_segs,
                    center_xy=(cx, cy),
                    mat_idx=int(mat_louver_idx),
                    cap_ends=True,
                    closed=False,
                    smooth=False,
                )
                louver_count += 1
                r_cur += pitch

    bm_local.normal_update()
    _v32_apply_box_uvs(bm_local, uv_lay, list(bm_local.faces), uv_scale=2.0)
    created = _v32_copy_local_bmesh_into(bm, bm_local, zone_name=zone_name, zone_meta=zone_meta)
    bm_local.free()

    return {
        "faces": created,
        "z_bot": z_sill - ed,
        "z_top": z_sill + ph,
        "r_min": r0,
        "r_max": r1,
        "louver_bars": louver_count,
    }


# ---------------------------------------------------------------------------
# v3.3 Coplanar Z-Fighting Resolver & Welded Opening Fascia Builder (`vflib.arch.*`)
# ---------------------------------------------------------------------------

def _v33_clip_poly_2d(
    subject: list[tuple[float, float]],
    clip: list[tuple[float, float]],
) -> list[tuple[float, float]]:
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
        s_in = (ex * (sy - ay) - ey * (sx - ax)) >= -1e-10
        for px, py in inp:
            p_in = (ex * (py - ay) - ey * (px - ax)) >= -1e-10
            if p_in:
                if not s_in:
                    dx, dy = px - sx, py - sy
                    denom = ex * dy - ey * dx
                    if abs(denom) > 1e-14:
                        t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                        out.append((sx + t * dx, sy + t * dy))
                out.append((px, py))
            elif s_in:
                dx, dy = px - sx, py - sy
                denom = ex * dy - ey * dx
                if abs(denom) > 1e-14:
                    t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                    out.append((sx + t * dx, sy + t * dy))
            sx, sy, s_in = px, py, p_in
    return out


def _v33_face_overlap_fraction(
    pts_a: Sequence[Vector],
    n_a: Vector,
    pts_b: Sequence[Vector],
) -> tuple[float, float]:
    """Return `(overlap_area / area_a, overlap_area)` projected onto `n_a`'s tangent plane."""
    u = n_a.orthogonal()
    if u.length < 1e-8:
        return 0.0, 0.0
    u.normalize()
    v = n_a.cross(u)
    if v.length < 1e-8:
        return 0.0, 0.0
    v.normalize()

    pa = [(float(p.dot(u)), float(p.dot(v))) for p in pts_a]
    pb = [(float(p.dot(u)), float(p.dot(v))) for p in pts_b]
    sa = _signed_area_2d(pa)
    sb = _signed_area_2d(pb)
    area_a = abs(sa)
    area_b = abs(sb)
    if area_a < 1e-10 or area_b < 1e-10:
        return 0.0, 0.0
    if sa < 0.0:
        pa.reverse()
    if sb < 0.0:
        pb.reverse()
    # Fast 2D AABB reject
    if (
        max(p[0] for p in pa) < min(p[0] for p in pb) - 1e-7
        or max(p[0] for p in pb) < min(p[0] for p in pa) - 1e-7
        or max(p[1] for p in pa) < min(p[1] for p in pb) - 1e-7
        or max(p[1] for p in pb) < min(p[1] for p in pa) - 1e-7
    ):
        return 0.0, 0.0
    clipped = _v33_clip_poly_2d(pa, pb)
    if len(clipped) < 3:
        return 0.0, 0.0
    ov_a = abs(_signed_area_2d(clipped))
    return ov_a / area_a, ov_a


def resolve_coplanar_zfighting_faces(
    target: bmesh.types.BMesh | bpy.types.Object,
    ref: bmesh.types.BMesh | bpy.types.Object | None = None,
    *,
    offset_tol_m: float = 0.0025,
    angle_tol_deg: float = 8.0,
    min_overlap_ratio: float = 0.35,
    include_opposite: bool = False,
    keep_preference: str = "larger_area",
) -> dict[str, int]:
    """Delete redundant coplanar Z-fighting faces from `target` (intra-mesh OR against `ref`, v3.3).

    Accepts either `bmesh.types.BMesh` or `bpy.types.Object` for both `target` and `ref`.
    When `ref` is provided, deletes any face in `target` whose plane lies within `offset_tol_m`
    (`2.5 mm` default) of a parallel same-facing face in `ref` with `>= min_overlap_ratio` 2D overlap.
    When `ref is None`, resolves intra-mesh duplicate/overlapping coplanar faces (keeping the
    larger-area or lower-index face per `keep_preference`).
    """
    from mathutils.bvhtree import BVHTree

    target_ob = target if isinstance(target, bpy.types.Object) else None
    ref_ob = ref if isinstance(ref, bpy.types.Object) else None

    if target_ob is not None:
        bm_t = bmesh.new()
        bm_t.from_mesh(target_ob.data)
        mw_t = target_ob.matrix_world.copy()
        inv_t = mw_t.inverted_safe()
        bm_t.transform(mw_t)
    else:
        bm_t = target
        inv_t = None

    bm_r = None
    free_ref = False
    if ref_ob is not None:
        bm_r = bmesh.new()
        bm_r.from_mesh(ref_ob.data)
        bm_r.transform(ref_ob.matrix_world)
        free_ref = True
    elif ref is not None:
        bm_r = ref

    cos_ang = math.cos(math.radians(max(0.5, float(angle_tol_deg))))
    tol = max(1e-5, float(offset_tol_m))
    opp_tol = min(tol, 0.0005)
    min_ov = max(0.05, min(1.0, float(min_overlap_ratio)))

    try:
        bm_t.verts.ensure_lookup_table()
        bm_t.edges.ensure_lookup_table()
        bm_t.faces.ensure_lookup_table()
        bm_t.normal_update()

        to_delete: set[int] = set()
        t_faces = list(bm_t.faces)

        if bm_r is not None:
            bm_r.verts.ensure_lookup_table()
            bm_r.faces.ensure_lookup_table()
            bm_r.normal_update()
            bvh_r = BVHTree.FromBMesh(bm_r)
            for ft in t_faces:
                nt = ft.normal
                if nt.length < 0.5 or len(ft.verts) < 3:
                    continue
                pts_t = [v.co for v in ft.verts]
                cen = ft.calc_center_median()
                probes = [cen] + [cen.lerp(p, 0.55) for p in pts_t[:4]]
                cand_ids: set[int] = set()
                for pr in probes:
                    for _, _, r_idx, _ in bvh_r.find_nearest_range(pr, tol * 1.5):
                        if r_idx is not None:
                            cand_ids.add(r_idx)
                for r_idx in cand_ids:
                    fr = bm_r.faces[r_idx]
                    nr = fr.normal
                    if nr.length < 0.5 or len(fr.verts) < 3:
                        continue
                    dot_n = float(nt.dot(nr))
                    if dot_n >= cos_ang:
                        lim_d = tol
                    elif include_opposite and dot_n <= -cos_ang:
                        lim_d = opp_tol
                    else:
                        continue
                    pd = abs(float((cen - fr.verts[0].co).dot(nr)))
                    if pd > lim_d:
                        continue
                    pts_r = [v.co for v in fr.verts]
                    if max(abs(float((p - fr.verts[0].co).dot(nr))) for p in pts_t) > lim_d * 1.5:
                        continue
                    frac, _ = _v33_face_overlap_fraction(pts_t, nt, pts_r)
                    if frac >= min_ov:
                        to_delete.add(ft.index)
                        break
        else:
            bvh_t = BVHTree.FromBMesh(bm_t)
            for ft in t_faces:
                if ft.index in to_delete:
                    continue
                nt = ft.normal
                if nt.length < 0.5 or len(ft.verts) < 3:
                    continue
                pts_t = [v.co for v in ft.verts]
                vset_t = {v.index for v in ft.verts}
                cen = ft.calc_center_median()
                probes = [cen] + [cen.lerp(p, 0.55) for p in pts_t[:4]]
                cand_ids = set()
                for pr in probes:
                    for _, _, j_idx, _ in bvh_t.find_nearest_range(pr, tol * 1.5):
                        if j_idx is not None and j_idx > ft.index and j_idx not in to_delete:
                            cand_ids.add(j_idx)
                for j_idx in sorted(cand_ids):
                    if ft.index in to_delete:
                        break
                    fj = bm_t.faces[j_idx]
                    if any(v.index in vset_t for v in fj.verts):
                        continue
                    nj = fj.normal
                    if nj.length < 0.5 or len(fj.verts) < 3:
                        continue
                    dot_n = float(nt.dot(nj))
                    if dot_n >= cos_ang:
                        lim_d = tol
                    elif include_opposite and dot_n <= -cos_ang:
                        lim_d = opp_tol
                    else:
                        continue
                    if abs(float((cen - fj.verts[0].co).dot(nj))) > lim_d:
                        continue
                    pts_j = [v.co for v in fj.verts]
                    if max(abs(float((p - fj.verts[0].co).dot(nj))) for p in pts_t) > lim_d * 1.5:
                        continue
                    frac_t, ov_a = _v33_face_overlap_fraction(pts_t, nt, pts_j)
                    area_t = max(1e-10, float(ft.calc_area()))
                    area_j = max(1e-10, float(fj.calc_area()))
                    frac_min = ov_a / min(area_t, area_j)
                    if frac_min >= min_ov or frac_t >= min_ov:
                        if keep_preference == "larger_area":
                            if area_t < area_j:
                                to_delete.add(ft.index)
                            else:
                                to_delete.add(fj.index)
                        else:
                            to_delete.add(fj.index)

        del_faces = [bm_t.faces[i] for i in sorted(to_delete) if 0 <= i < len(bm_t.faces)]
        n_del_faces = len(del_faces)
        if del_faces:
            bmesh.ops.delete(bm_t, geom=del_faces, context="FACES")
        orphan_e = [e for e in bm_t.edges if not e.link_faces]
        if orphan_e:
            bmesh.ops.delete(bm_t, geom=orphan_e, context="EDGES")
        orphan_v = [v for v in bm_t.verts if not v.link_faces]
        n_del_verts = len(orphan_v)
        if orphan_v:
            bmesh.ops.delete(bm_t, geom=orphan_v, context="VERTS")
        bm_t.normal_update()
        rem_faces = len(bm_t.faces)

        if target_ob is not None and inv_t is not None:
            bm_t.transform(inv_t)
            bm_t.to_mesh(target_ob.data)
            target_ob.data.update()
        return {
            "deleted_faces": n_del_faces,
            "deleted_verts": n_del_verts,
            "remaining_faces": rem_faces,
        }
    finally:
        if free_ref and bm_r is not None:
            bm_r.free()
        if target_ob is not None:
            bm_t.free()


def build_welded_opening_fascia_bmesh(
    bm: bmesh.types.BMesh,
    opening_loop_xy: Sequence[tuple[float, float]],
    z_bot: float,
    z_top: float,
    *,
    wall_thick: float = 0.045,
    mat_idx: int = 0,
    mat_trim_idx: int | None = None,
    trim_height: float = 0.025,
    trim_proj: float = 0.008,
    uv_scale: float = 1.0,
    zone_name: str = "opening_fascia",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build a 100% closed, watertight, welded pure-quad opening perimeter fascia collar (v3.3).

    Replaces ad-hoc stacked fascia boxes around stairwell cutouts, mezzanine wells, and ceiling
    openings with ONE single manifold quad loop:
      - Exact mitered outer backing wall (`wall_thick`) around `opening_loop_xy` (ZERO corner holes!).
      - Optional integrated flush bottom trim molding (`mat_trim_idx`, `trim_height`, `trim_proj`)
        on shared vertices (ZERO coplanar Z-fighting strips!).
      - Guaranteed outward normals (`+` signed volume), `0` open boundary edges, `0` ngons, clean UVs.
    """
    pts_raw = [(float(p[0]), float(p[1])) for p in opening_loop_xy]
    # Remove consecutive duplicates
    pts: list[tuple[float, float]] = []
    for p in pts_raw:
        if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-5:
            pts.append(p)
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-5:
        pts.pop()
    n = len(pts)
    if n < 3:
        raise ValueError(f"build_welded_opening_fascia_bmesh requires >= 3 unique loop points (got {n})")
    zb = float(z_bot)
    zt = float(z_top)
    if zt <= zb + 1e-4:
        raise ValueError(f"build_welded_opening_fascia_bmesh requires z_top > z_bot (got {zt:.4f} <= {zb:.4f})")

    # Enforce CCW winding in XY so outward normal from opening (into solid slab) is `(dy, -dx)`
    if _signed_area_2d(pts) < 0.0:
        pts.reverse()

    wt = max(0.006, float(wall_thick))
    use_trim = (mat_trim_idx is not None) and (float(trim_height) > 1e-4) and (float(trim_height) < (zt - zb) - 0.005)
    th = min(float(trim_height), (zt - zb) * 0.40) if use_trim else 0.0
    tp = max(0.0, float(trim_proj)) if use_trim else 0.0

    def _offset_loop(offset_out: float) -> list[tuple[float, float]]:
        out_pts: list[tuple[float, float]] = []
        for i in range(n):
            p_prev = pts[(i - 1) % n]
            p_cur = pts[i]
            p_next = pts[(i + 1) % n]
            e0 = Vector((p_cur[0] - p_prev[0], p_cur[1] - p_prev[1]))
            e1 = Vector((p_next[0] - p_cur[0], p_next[1] - p_cur[1]))
            if e0.length < 1e-8 or e1.length < 1e-8:
                out_pts.append(p_cur)
                continue
            e0.normalize()
            e1.normalize()
            # Outward (right-hand of CCW edge) normal
            n0 = Vector((e0.y, -e0.x))
            n1 = Vector((e1.y, -e1.x))
            bis = n0 + n1
            if bis.length < 1e-6:
                m_vec = n0 * offset_out
            else:
                bis.normalize()
                denom = max(0.32, float(bis.dot(n0)))  # Clamp miter factor <= ~3.1x
                m_vec = bis * (offset_out / denom)
            out_pts.append((p_cur[0] + float(m_vec.x), p_cur[1] + float(m_vec.y)))
        return out_pts

    outer_pts = _offset_loop(wt)
    # Closed cross-section profile around each station `i`: list of `(offset_from_inner, z, mat_seg)`
    # Ordered around perimeter of wall cross-section:
    if use_trim and tp > 1e-5:
        trim_pts = _offset_loop(-tp)
        # 6-point stepped cross-section: outer-bot -> outer-top -> inner-top -> inner-trim-top -> trim-proj-top -> trim-proj-bot
        ring_coords = [
            [(outer_pts[i][0], outer_pts[i][1], zb) for i in range(n)],
            [(outer_pts[i][0], outer_pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zb + th) for i in range(n)],
            [(trim_pts[i][0], trim_pts[i][1], zb + th) for i in range(n)],
            [(trim_pts[i][0], trim_pts[i][1], zb) for i in range(n)],
        ]
        seg_mats = [int(mat_idx), int(mat_idx), int(mat_idx), int(mat_trim_idx), int(mat_trim_idx), int(mat_trim_idx)]
    elif use_trim:
        # Flush mitered trim band (tp == 0, shared vertices at z = zb + th)
        ring_coords = [
            [(outer_pts[i][0], outer_pts[i][1], zb) for i in range(n)],
            [(outer_pts[i][0], outer_pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zb + th) for i in range(n)],
            [(pts[i][0], pts[i][1], zb) for i in range(n)],
        ]
        seg_mats = [int(mat_idx), int(mat_idx), int(mat_idx), int(mat_trim_idx), int(mat_trim_idx)]
    else:
        ring_coords = [
            [(outer_pts[i][0], outer_pts[i][1], zb) for i in range(n)],
            [(outer_pts[i][0], outer_pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zt) for i in range(n)],
            [(pts[i][0], pts[i][1], zb) for i in range(n)],
        ]
        seg_mats = [int(mat_idx)] * 4

    m_prof = len(ring_coords)
    bm_local = bmesh.new()
    uv_lay = bm_local.loops.layers.uv.new("UVMap")
    v_rings = [[bm_local.verts.new(co) for co in r_list] for r_list in ring_coords]
    for i in range(n):
        j = (i + 1) % n
        for k in range(m_prof):
            kn = (k + 1) % m_prof
            f = bm_local.faces.new((v_rings[k][i], v_rings[k][j], v_rings[kn][j], v_rings[kn][i]))
            f.material_index = seg_mats[k]
            f.smooth = True

    quadflow.ensure_all_islands_outward(bm_local)
    bm_local.normal_update()
    _v32_apply_box_uvs(bm_local, uv_lay, list(bm_local.faces), uv_scale=max(1e-4, float(uv_scale)))
    created = _v32_copy_local_bmesh_into(bm, bm_local, zone_name=zone_name, zone_meta=zone_meta)
    bm_local.free()
    return {
        "faces": created,
        "loop_verts": n,
        "z_bot": zb,
        "z_top": zt,
        "wall_thick": wt,
    }


__all__ = [
    "Footprint2D",
    "OpeningRecord",
    "WallShellBuilder",
    "add_anchored_radial_beam_bmesh",
    "add_breeze_block_screen",
    "add_concentric_ring_floor_bmesh",
    "add_continuous_balustrade_bmesh",
    "add_curtain_wall",
    "add_curtain_wall_bmesh",
    "add_curved_parapet_facade",
    "add_curved_parapet_facade_bmesh",
    "add_facade_pilasters",
    "add_facade_pilasters_bmesh",
    "add_fluted_column_wrap",
    "add_fluted_column_wrap_bmesh",
    "add_fluted_tambour_arc_bmesh",
    "add_flush_mounted_plaque_bmesh",
    "add_plinth",
    "add_portal_frame",
    "add_portal_frame_bmesh",
    "add_rooftop_hvac_bmesh",
    "add_rooftop_hvac_unit",
    "add_site_pavement_slab",
    "add_skylight",
    "add_skylight_bmesh",
    "add_sloped_mullion_plinth_bmesh",
    "add_swept_canopy_marquee",
    "add_swept_canopy_marquee_bmesh",
    "add_swept_profile_arc_bmesh",
    "add_wall_louver_vent",
    "add_wall_louver_vent_bmesh",
    "add_window_assembly",
    "add_window_assembly_bmesh",
    "apply_clean_boolean",
    "build_mitered_u_arch_surround_bmesh",
    "build_parapet_coping",
    "build_parapet_coping_bmesh",
    "build_quad_extruded_threshold_bmesh",
    "build_streetlight_fixture",
    "build_watertight_pavement_regions",
    "build_welded_opening_fascia_bmesh",
    "collect_glass_objects",
    "extrude_quad_pad_hinge_bmesh",
    "extrude_quad_pad_pull_handle_bmesh",
    "finalize_hard_surface",
    "resolve_coplanar_zfighting_faces",
    "snap_boundary_vertices_to_mesh_surface",
    "snap_bridge_to_host_bmesh",
    "split_glass_from_object",
    "survey_cylindrical_shell_envelope",
    "sweep_profile_along_path",
    "tag_window_metadata",
    "weld_mesh_islands_manifold",
    "weld_t_junctions_bmesh",
    "weld_wall_solids",
]
