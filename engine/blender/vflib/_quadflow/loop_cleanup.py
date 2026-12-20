"""Hard-surface local density transitions & coplanar loop cleanup (`vflib._quadflow.loop_cleanup`)."""
from __future__ import annotations

import math
from typing import Any, Sequence

from ._core import (
    BVHTree,
    Euler,
    Matrix,
    Vector,
    _apply_uv_rect_to_faces,
    bmesh,
    bpy,
)


def emit_local_density_transition(
    bm: Any,
    dense_verts: Sequence[Any],
    sparse_verts: Sequence[Any],
    *,
    pure_quad: bool = False,
    flip: bool = False,
    mat_idx: int = 0,
    max_aspect: float = 8.0,
    min_angle_deg: float = 15.0,
    max_corner_valence: int = 6,
) -> list[Any]:
    """Step edge density down locally across a flat strip (`dense_verts` -> `sparse_verts`).

    Uses atomic hard-surface patterns (`3->1` all-quad trapezoid, `4->2` all-quad diamond,
    `3->2` midpoint triangle, `2->1` kite/tri) with minimax aspect-balanced row heights and
    buffered top-bridge cascades for `N > 3 * M` so corner vertices NEVER accumulate starburst
    poles (`<= max_corner_valence`) and thin margins avoid needle cascades (`max_aspect`, `min_angle_deg`).
    """
    d_list = list(dense_verts)
    s_list = list(sparse_verts)
    if len(d_list) < 2 or len(s_list) < 2:
        return []
    if len(d_list) < len(s_list):
        return emit_local_density_transition(
            bm,
            s_list,
            d_list,
            pure_quad=pure_quad,
            flip=(not flip),
            mat_idx=mat_idx,
            max_aspect=max_aspect,
            min_angle_deg=min_angle_deg,
            max_corner_valence=max_corner_valence,
        )

    created: list[Any] = []
    mi = int(mat_idx)
    max_asp = max(2.0, float(max_aspect))
    min_ang_rad = math.radians(max(5.0, float(min_angle_deg)))
    _max_cval = max(4, int(max_corner_valence))

    def _emit_f(vs: Sequence[Any]) -> None:
        ordered = list(reversed(vs)) if flip else list(vs)
        if len(set(ordered)) < 3:
            return
        if len(ordered) == 4:
            p0, p1, p2, p3 = (v.co for v in ordered)
            # Check strict convexity & planarity on BOTH diagonals before emitting a quad;
            # concave / twisted quads split cleanly along the valid positive diagonal!
            c0 = (p1 - p0).cross(p2 - p0)
            c1 = (p2 - p0).cross(p3 - p0)
            c2 = (p2 - p1).cross(p3 - p1)
            c3 = (p3 - p1).cross(p0 - p1)
            l0, l1, l2, l3 = float(c0.length), float(c1.length), float(c2.length), float(c3.length)
            dot02 = float((c0 / l0).dot(c1 / l1)) if (l0 > 1e-12 and l1 > 1e-12) else -1.0
            dot13 = float((c2 / l2).dot(c3 / l3)) if (l2 > 1e-12 and l3 > 1e-12) else -1.0
            if dot02 < 0.72 or dot13 < 0.72:
                if dot13 > dot02:
                    tri_pair = ((ordered[1], ordered[2], ordered[3]), (ordered[1], ordered[3], ordered[0]))
                else:
                    tri_pair = ((ordered[0], ordered[1], ordered[2]), (ordered[0], ordered[2], ordered[3]))
                for tv in tri_pair:
                    if len(set(tv)) == 3:
                        try:
                            f = bm.faces.new(tv)
                            f.material_index = mi
                            created.append(f)
                        except ValueError:
                            pass
                return
            if not pure_quad:
                # For rigid flat-face transitions (`pure_quad=False`), if a single quad still falls below
                # the 22-deg quad floor (16..22 deg skewed transition quad), split ONLY that quad along its
                # better diagonal into 2 clean >=15-deg flat-face transition triangles!
                q_pts = (p0, p1, p2, p3)
                ma_q, ar_q = _poly_min_ang_and_ar(q_pts)
                if ma_q < 22.3 or ar_q > 9.5:
                    sc_q = _score_candidate((q_pts,))
                    da = ((ordered[0], ordered[1], ordered[2]), (ordered[0], ordered[2], ordered[3]))
                    db = ((ordered[1], ordered[2], ordered[3]), (ordered[1], ordered[3], ordered[0]))
                    best_pair = max((da, db), key=lambda pr: _score_candidate([[v.co for v in tv] for tv in pr]))
                    if _score_candidate([[v.co for v in tv] for tv in best_pair])[0] > sc_q[0]:
                        for tv in best_pair:
                            if len(set(tv)) == 3:
                                try:
                                    f = bm.faces.new(tv)
                                    f.material_index = mi
                                    created.append(f)
                                except ValueError:
                                    pass
                        return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            created.append(f)
        except ValueError:
            pass

    def _arc_params(vs: Sequence[Any]) -> list[float]:
        acc = [0.0]
        for i in range(len(vs) - 1):
            acc.append(acc[-1] + float((vs[i + 1].co - vs[i].co).length))
        tot = acc[-1]
        if tot < 1e-12:
            denom = max(1, len(vs) - 1)
            return [i / float(denom) for i in range(len(vs))]
        return [a / tot for a in acc]

    def _sample_poly(vs: Sequence[Any], params: Sequence[float], u: float) -> Any:
        uc = max(0.0, min(1.0, float(u)))
        for i in range(len(params) - 1):
            if uc <= params[i + 1] + 1e-9 or i == len(params) - 2:
                span = max(1e-12, params[i + 1] - params[i])
                t = max(0.0, min(1.0, (uc - params[i]) / span))
                return vs[i].co.lerp(vs[i + 1].co, t)
        return vs[-1].co.copy()

    def _strip_wh(d: Sequence[Any], s: Sequence[Any]) -> tuple[float, float]:
        w = float((s[-1].co - s[0].co).length)
        h = 0.5 * (float((s[0].co - d[0].co).length) + float((s[-1].co - d[-1].co).length))
        return w, h

    def _emit_1_to_1(d: Sequence[Any], s: Sequence[Any]) -> None:
        if not pure_quad:
            q_pts = (d[0].co, d[1].co, s[1].co, s[0].co)
            ma_q, ar_q = _poly_min_ang_and_ar(q_pts)
            if ma_q < 22.2 or ar_q > 9.5:
                d_a = ((d[0], d[1], s[1]), (d[0], s[1], s[0]))
                d_b = ((d[0], d[1], s[0]), (d[1], s[1], s[0]))
                sc_q = _score_candidate((q_pts,))
                best_d = max((d_a, d_b), key=lambda cs: _score_candidate([[v.co for v in f] for f in cs]))
                if _score_candidate([[v.co for v in f] for f in best_d])[0] > sc_q[0]:
                    for f_vs in best_d:
                        _emit_f(f_vs)
                    return
        _emit_f((d[0], d[1], s[1], s[0]))

    def _poly_min_ang_and_ar(pts: Sequence[Any]) -> tuple[float, float]:
        """Exact 3D-planar minimum interior angle (deg) and 2D OBB aspect ratio of a convex 3/4-gon."""
        nv = len(pts)
        if nv < 3:
            return 0.0, 1e9
        e0 = pts[1] - pts[0]
        e1 = pts[2] - pts[0]
        n = e0.cross(e1)
        if n.length < 1e-12:
            return 0.0, 1e9
        n.normalize()
        # Check strict convexity in plane of `n`
        min_a = 180.0
        for k in range(nv):
            pa, pb, pc = pts[(k - 1) % nv], pts[k], pts[(k + 1) % nv]
            u0 = pa - pb
            u1 = pc - pb
            l0, l1 = float(u0.length), float(u1.length)
            if l0 < 1e-9 or l1 < 1e-9:
                return 0.0, 1e9
            if float(u1.cross(u0).dot(n)) <= 1e-12:
                return 0.0, 1e9
            ang = math.degrees(math.acos(max(-1.0, min(1.0, float(u0.dot(u1)) / (l0 * l1)))))
            if ang < min_a:
                min_a = ang
        # 2D OBB aspect ratio over edges
        best_area = 1e18
        best_ar = 1e9
        for k in range(nv):
            ev = pts[(k + 1) % nv] - pts[k]
            el = float(ev.length)
            if el < 1e-9:
                continue
            tx = ev / el
            ty = n.cross(tx)
            us_p = [float(p.dot(tx)) for p in pts]
            vs_p = [float(p.dot(ty)) for p in pts]
            du_p = max(us_p) - min(us_p)
            dv_p = max(vs_p) - min(vs_p)
            if du_p * dv_p < best_area:
                best_area = du_p * dv_p
                best_ar = max(du_p, dv_p) / max(1e-12, min(du_p, dv_p))
        return min_a, best_ar

    def _score_candidate(polys: Sequence[Sequence[Any]]) -> tuple[float, float]:
        """Score a candidate face decomposition; higher is better (strictly enforces quad>=22.5, tri>=16, AR<=8.5)."""
        worst_margin = 180.0
        worst_ar = 0.0
        for poly in polys:
            ma, ar = _poly_min_ang_and_ar(poly)
            if ma <= 0.5:
                return (-1e9, -1e9)
            req_a = 22.5 if len(poly) == 4 else 16.0
            margin = ma - req_a
            if ar > 8.5:
                margin -= (ar - 8.5) * 6.0
            if margin < worst_margin:
                worst_margin = margin
            if ar > worst_ar:
                worst_ar = ar
        return (worst_margin, -worst_ar)

    def _emit_2_to_1(d: Sequence[Any], s: Sequence[Any]) -> None:
        cands = [
            ((d[0], d[1], s[0]), (d[1], d[2], s[1], s[0])),
            ((d[0], d[1], s[1], s[0]), (d[1], d[2], s[1])),
        ]
        if not pure_quad:
            cands.append(((d[0], d[1], s[0]), (d[1], s[1], s[0]), (d[1], d[2], s[1])))
        best_c = max(cands, key=lambda cs: _score_candidate([[v.co for v in f] for f in cs]))
        for f_vs in best_c:
            _emit_f(f_vs)

    def _emit_3_to_2(d: Sequence[Any], s: Sequence[Any]) -> None:
        _emit_f((d[0], d[1], s[1], s[0]))
        _emit_f((d[1], d[2], s[1]))
        _emit_f((d[2], d[3], s[2], s[1]))

    def _proj_u_on_seg(pt: Any, sa: Any, sb: Any) -> float:
        ab = sb.co - sa.co
        l2 = float(ab.length_squared)
        if l2 < 1e-18:
            return 0.5
        return max(0.0, min(1.0, float((pt - sa.co).dot(ab)) / l2))

    def _emit_3_to_1(d: Sequence[Any], s: Sequence[Any]) -> None:
        # Minimax-angle 4-quad 3->1 transition; when `pure_quad=False` and a thin flat rigid margin
        # cannot achieve >= 22.5 deg in 4 height-halved quads, seamlessly upgrades to the full-height
        # Center-Quad + 2-Fat-Side-Tris pattern (ZERO <22 deg quads, ZERO <16 deg tris, AR <= 8.0!).
        w, h = _strip_wh(d, s)
        du = _arc_params(d)
        u_d0 = _proj_u_on_seg(d[0].co, s[0], s[1])
        u_d3 = _proj_u_on_seg(d[3].co, s[0], s[1])
        u_s1 = _proj_u_on_seg(d[1].co, s[0], s[1])
        u_s2 = _proj_u_on_seg(d[2].co, s[0], s[1])
        is_rect = (u_d0 <= 0.02) and (u_d3 >= 0.98)

        best_q_score = (-1e9, -1e9)
        best_p1_co = None
        best_p2_co = None
        s0c, s1c = s[0].co, s[1].co
        d0c, d1c, d2c, d3c = d[0].co, d[1].co, d[2].co, d[3].co

        for t_cand in (0.24, 0.34, 0.44, 0.54):
            for sh_cand in (0.0, 0.35, 0.65):
                if is_rect:
                    u1 = du[1] * (1.0 - sh_cand * t_cand)
                    u2 = 1.0 - (1.0 - du[2]) * (1.0 - sh_cand * t_cand)
                    if u2 <= u1 + 1e-4:
                        continue
                    p1_c = _sample_poly(d, du, u1).lerp(s0c.lerp(s1c, u1), t_cand)
                    p2_c = _sample_poly(d, du, u2).lerp(s0c.lerp(s1c, u2), t_cand)
                else:
                    u1 = max(0.05, u_s1 * (1.0 - 0.50 * sh_cand))
                    u2 = min(0.95, 1.0 - (1.0 - u_s2) * (1.0 - 0.50 * sh_cand))
                    if u2 <= u1 + 0.04:
                        continue
                    p1_c = d1c.lerp(s0c.lerp(s1c, u1), t_cand)
                    p2_c = d2c.lerp(s0c.lerp(s1c, u2), t_cand)
                sc = _score_candidate([
                    (d0c, d1c, p1_c, s0c),
                    (d1c, d2c, p2_c, p1_c),
                    (d2c, d3c, s1c, p2_c),
                    (p1_c, p2_c, s1c, s0c),
                ])
                if sc > best_q_score:
                    best_q_score = sc
                    best_p1_co = p1_c
                    best_p2_co = p2_c

        if (not pure_quad) and best_q_score[0] < 0.0:
            # Test full-height 1-Quad + 2-Fat-Side-Tris (avoids halving thin flat rigid margins!)
            alt_polys = ((d0c, d1c, s0c), (d1c, d2c, s1c, s0c), (d2c, d3c, s1c))
            sc_alt = _score_candidate(alt_polys)
            if sc_alt[0] > best_q_score[0]:
                _emit_f((d[0], d[1], s[0]))
                _emit_f((d[1], d[2], s[1], s[0]))
                _emit_f((d[2], d[3], s[1]))
                return

        if best_p1_co is None or best_p2_co is None:
            best_p1_co = d1c.lerp(s0c.lerp(s1c, u_s1), 0.44)
            best_p2_co = d2c.lerp(s0c.lerp(s1c, u_s2), 0.44)

        p1 = bm.verts.new(best_p1_co)
        p2 = bm.verts.new(best_p2_co)
        _emit_f((d[0], d[1], p1, s[0]))
        _emit_f((d[1], d[2], p2, p1))
        _emit_f((d[2], d[3], s[1], p2))
        _emit_f((p1, p2, s[1], s[0]))

    def _emit_4_to_2(d: Sequence[Any], s: Sequence[Any]) -> None:
        # Minimax-angle 6-quad 4->2 diamond; when `pure_quad=False` and thin rigid margin fails >= 22.5 deg,
        # compares clean paired 2->1 transitions and chooses the strictly higher-angle decomposition!
        du = _arc_params(d)
        su = _arc_params(s)
        u_d0 = _proj_u_on_seg(d[0].co, s[0], s[2])
        u_d4 = _proj_u_on_seg(d[4].co, s[0], s[2])
        is_rect = (u_d0 <= 0.02) and (u_d4 >= 0.98)
        u_s1 = _proj_u_on_seg(d[1].co, s[0], s[2])
        u_s3 = _proj_u_on_seg(d[3].co, s[0], s[2])
        d0c, d1c, d2c, d3c, d4c = d[0].co, d[1].co, d[2].co, d[3].co, d[4].co
        s0c, s1c, s2c = s[0].co, s[1].co, s[2].co

        best_q_score = (-1e9, -1e9)
        best_pts = None
        for t_cand in (0.28, 0.38, 0.48):
            for sh_cand in (0.0, 0.48):
                if is_rect:
                    u1 = du[1] * (1.0 - sh_cand * t_cand)
                    u2 = 1.0 - (1.0 - du[3]) * (1.0 - sh_cand * t_cand)
                    if u1 >= du[2] - 1e-4 or u2 <= du[2] + 1e-4:
                        continue
                    p1_c = _sample_poly(d, du, u1).lerp(_sample_poly(s, su, u1), t_cand)
                    p2_c = _sample_poly(d, du, u2).lerp(_sample_poly(s, su, u2), t_cand)
                else:
                    u1 = max(0.04, u_s1 * (1.0 - 0.40 * sh_cand))
                    u2 = min(0.96, 1.0 - (1.0 - u_s3) * (1.0 - 0.40 * sh_cand))
                    p1_c = d1c.lerp(_sample_poly(s, su, u1), t_cand)
                    p2_c = d3c.lerp(_sample_poly(s, su, u2), t_cand)
                m_c = d2c.lerp(s1c, t_cand)
                sc = _score_candidate([
                    (d0c, d1c, p1_c, s0c),
                    (d1c, d2c, m_c, p1_c),
                    (d2c, d3c, p2_c, m_c),
                    (d3c, d4c, s2c, p2_c),
                    (p1_c, m_c, s1c, s0c),
                    (m_c, p2_c, s2c, s1c),
                ])
                if sc > best_q_score:
                    best_q_score = sc
                    best_pts = (p1_c, m_c, p2_c)

        if (not pure_quad) and best_q_score[0] < 0.0:
            # Compare symmetric full-height paired 2->1 transitions
            alt_l = max(
                (((d0c, d1c, s0c), (d1c, d2c, s1c, s0c)), ((d0c, d1c, s1c, s0c), (d1c, d2c, s1c))),
                key=_score_candidate,
            )
            alt_r = max(
                (((d2c, d3c, s1c), (d3c, d4c, s2c, s1c)), ((d2c, d3c, s2c, s1c), (d3c, d4c, s2c))),
                key=_score_candidate,
            )
            sc_alt = _score_candidate(alt_l + alt_r)
            if sc_alt[0] > best_q_score[0]:
                _emit_2_to_1(d[0:3], s[0:2])
                _emit_2_to_1(d[2:5], s[1:3])
                return

        if best_pts is None:
            best_pts = (
                d1c.lerp(_sample_poly(s, su, u_s1), 0.44),
                d2c.lerp(s1c, 0.44),
                d3c.lerp(_sample_poly(s, su, u_s3), 0.44),
            )
        p1 = bm.verts.new(best_pts[0])
        m = bm.verts.new(best_pts[1])
        p2 = bm.verts.new(best_pts[2])
        _emit_f((d[0], d[1], p1, s[0]))
        _emit_f((d[1], d[2], m, p1))
        _emit_f((d[2], d[3], p2, m))
        _emit_f((d[3], d[4], s[2], p2))
        _emit_f((p1, m, s[1], s[0]))
        _emit_f((m, p2, s[2], s[1]))

    def _emit_single_row(d: Sequence[Any], s: Sequence[Any]) -> None:
        n_d = len(d) - 1
        n_s = len(s) - 1
        if n_d == n_s:
            for j in range(n_s):
                _emit_1_to_1(d[j : j + 2], s[j : j + 2])
            return

        # Geometric closest-arc DP: align sparse vertices `s[si]` to their geometrically closest
        # dense vertices `d[di]` along chord `s[0] -> s[-1]` so non-uniform bay ticks NEVER shear
        # 1:1 quads sideways by 8-12 mm across narrow margins!
        chord_l2 = float((s[-1].co - s[0].co).length_squared)
        if chord_l2 > 1e-12:
            du_p = [_proj_u_on_seg(v.co, s[0], s[-1]) for v in d]
            su_p = [_proj_u_on_seg(v.co, s[0], s[-1]) for v in s]
        else:
            du_p = _arc_params(d)
            su_p = _arc_params(s)

        chunks: list[int] | None = None
        if n_s >= 2 and n_d <= 3 * n_s and ((n_d - n_s) % 2 == 0):
            # Pure-quad exact DP using atomic (1->1), (3->1), and paired (4->2) steps
            INF_C = 1e18
            dp_c = [[INF_C] * (n_d + 1) for _ in range(n_s + 1)]
            par_c: list[list[tuple[int, int, tuple[int, ...]] | None]] = [[None] * (n_d + 1) for _ in range(n_s + 1)]
            dp_c[0][0] = 0.0
            for si_p in range(n_s):
                for di_p in range(n_d + 1):
                    cur_c = dp_c[si_p][di_p]
                    if cur_c >= 1e17:
                        continue
                    # 1->1
                    if di_p + 1 <= n_d:
                        c1 = cur_c + (du_p[di_p + 1] - su_p[si_p + 1]) ** 2
                        if c1 < dp_c[si_p + 1][di_p + 1]:
                            dp_c[si_p + 1][di_p + 1] = c1
                            par_c[si_p + 1][di_p + 1] = (si_p, di_p, (1,))
                    # 3->1
                    if di_p + 3 <= n_d:
                        c3 = cur_c + (du_p[di_p + 3] - su_p[si_p + 1]) ** 2 + 1.0e-5
                        if c3 < dp_c[si_p + 1][di_p + 3]:
                            dp_c[si_p + 1][di_p + 3] = c3
                            par_c[si_p + 1][di_p + 3] = (si_p, di_p, (3,))
                    # 4->2 (emitted as two adjacent `2` chunks -> `_emit_4_to_2`)
                    if si_p + 2 <= n_s and di_p + 4 <= n_d:
                        c42 = (
                            cur_c
                            + (du_p[di_p + 2] - su_p[si_p + 1]) ** 2
                            + (du_p[di_p + 4] - su_p[si_p + 2]) ** 2
                            + 5.0e-6
                        )
                        if c42 < dp_c[si_p + 2][di_p + 4]:
                            dp_c[si_p + 2][di_p + 4] = c42
                            par_c[si_p + 2][di_p + 4] = (si_p, di_p, (2, 2))
            if dp_c[n_s][n_d] < 1e17:
                rev_ch: list[int] = []
                cs, cd = n_s, n_d
                while cs > 0 or cd > 0:
                    step = par_c[cs][cd]
                    if step is None:
                        rev_ch = []
                        break
                    ps, pd, ks = step
                    for kk in reversed(ks):
                        rev_ch.append(kk)
                    cs, cd = ps, pd
                if rev_ch and len(rev_ch) == n_s:
                    chunks = list(reversed(rev_ch))
        elif n_s >= 2 and n_d > n_s:
            max_k = max(3, int(math.ceil(n_d / float(n_s))) + 1)
            INF_C = 1e18
            dp_c = [[INF_C] * (n_d + 1) for _ in range(n_s + 1)]
            par_k: list[list[tuple[int, int] | None]] = [[None] * (n_d + 1) for _ in range(n_s + 1)]
            dp_c[0][0] = 0.0
            for si_p in range(n_s):
                for di_p in range(n_d):
                    cur_c = dp_c[si_p][di_p]
                    if cur_c >= 1e17:
                        continue
                    for kk in range(1, min(max_k, n_d - di_p) + 1):
                        extra_p = 0.002 * max(0, kk - 3) ** 2
                        ck = cur_c + (du_p[di_p + kk] - su_p[si_p + 1]) ** 2 + extra_p
                        if ck < dp_c[si_p + 1][di_p + kk]:
                            dp_c[si_p + 1][di_p + kk] = ck
                            par_k[si_p + 1][di_p + kk] = (di_p, kk)
            if dp_c[n_s][n_d] < 1e17:
                rev_ch = []
                cs, cd = n_s, n_d
                while cs > 0:
                    step_k = par_k[cs][cd]
                    if step_k is None:
                        rev_ch = []
                        break
                    pd, kk = step_k
                    rev_ch.append(kk)
                    cs, cd = cs - 1, pd
                if rev_ch and len(rev_ch) == n_s:
                    chunks = list(reversed(rev_ch))

        if chunks is None:
            if ((n_d - n_s) % 2 == 0) and (n_s <= n_d <= 3 * n_s):
                m3 = (n_d - n_s) // 2
                chunks = [1] * n_s
                if m3 > 0:
                    for q in range(m3):
                        idx3 = int(math.floor(((q + 0.5) * n_s) / float(m3)))
                        idx3 = max(0, min(n_s - 1, idx3))
                        while chunks[idx3] == 3:
                            idx3 = (idx3 + 1) % n_s
                        chunks[idx3] = 3
            else:
                chunks = [
                    int(math.floor(((j + 1) * n_d) / float(n_s))) - int(math.floor((j * n_d) / float(n_s)))
                    for j in range(n_s)
                ]
        di = 0
        si = 0
        while si < n_s:
            k0 = chunks[si]
            if si + 1 < n_s and k0 == 2 and chunks[si + 1] == 2:
                _emit_4_to_2(d[di : di + 5], s[si : si + 3])
                di += 4
                si += 2
                continue
            if si + 2 < n_s and k0 == 1 and chunks[si + 1] == 2 and chunks[si + 2] == 2:
                _emit_1_to_1(d[di : di + 2], s[si : si + 2])
                di += 1
                si += 1
                continue
            if si + 1 < n_s and ((k0 == 2 and chunks[si + 1] == 1) or (k0 == 1 and chunks[si + 1] == 2)):
                _emit_3_to_2(d[di : di + 4], s[si : si + 3])
                di += 3
                si += 2
                continue
            if k0 == 1:
                _emit_1_to_1(d[di : di + 2], s[si : si + 2])
            elif k0 == 2:
                _emit_2_to_1(d[di : di + 3], s[si : si + 2])
            elif k0 == 3:
                _emit_3_to_1(d[di : di + 4], s[si : si + 2])
            else:
                _emit_cascade_to_one(d[di : di + k0 + 1], s[si : si + 2], depth=0)
            di += k0
            si += 1

    def _emit_cascade_to_one(d: Sequence[Any], s_pair: Sequence[Any], depth: int = 0) -> None:
        # Buffered 3:1 pyramid reduction N -> 1 with 100% UNBROKEN side edges `(d[0],s[0])` & `(d[-1],s[1])`!
        # - Emits AT MOST +1 interior spoke onto `s_pair[0]` and `s_pair[1]` regardless of `n_d`
        #   (eliminating corner starburst dumps `<= max_corner_valence`).
        # - Uses an iterative 3:1 pyramid (`N -> ceil(N/3) -> ... -> <=3 -> [t_l, t_r]`) instead of
        #   shaving 2 verts per recursive level — ZERO stacked full-width elongated ribbons!
        n_d = len(d) - 1
        if n_d <= 3:
            _emit_single_row(d, s_pair)
            return

        du = _arc_params(d)
        w, h = _strip_wh(d, s_pair)
        thin_strip = (h > 1e-9) and ((w / h) > 0.45 * max_asp)

        # Reserve balanced height for bottom buffer quad `(t_l, t_r, s1, s0)` and upper pyramid.
        # Trapezoid-safe: on flaring cutout bays (`not is_rect`), drop `t_l`/`t_r` straight from
        # `d[1]`/`d[-2]` toward their perpendicular projections on `s_pair` -> 90-deg corners, ZERO
        # 1.3-deg collinear darts along slanted bay side edges!
        w_cur_est = max(1e-9, float((d[-2].co - d[1].co).length))
        t_top = max(0.38, min(0.50, w_cur_est / (w_cur_est + max(1e-9, w)))) if thin_strip else 0.48
        u_d0 = _proj_u_on_seg(d[0].co, s_pair[0], s_pair[1])
        u_dN = _proj_u_on_seg(d[-1].co, s_pair[0], s_pair[1])
        u_s1 = _proj_u_on_seg(d[1].co, s_pair[0], s_pair[1])
        u_sN1 = _proj_u_on_seg(d[-2].co, s_pair[0], s_pair[1])
        is_rect = (u_d0 <= 0.02) and (u_dN >= 0.98)

        if is_rect:
            u_lo = du[1] * (1.0 - 0.36 * t_top)
            u_hi = 1.0 - (1.0 - du[-2]) * (1.0 - 0.36 * t_top)
            if u_hi <= u_lo + 1e-4:
                u_lo, u_hi = du[1], du[-2]
            if u_hi <= u_lo + 1e-4:
                u_lo, u_hi = 0.28, 0.72
            pl_d = _sample_poly(d, du, u_lo)
            pr_d = _sample_poly(d, du, u_hi)
            pl_s = s_pair[0].co.lerp(s_pair[1].co, u_lo)
            pr_s = s_pair[0].co.lerp(s_pair[1].co, u_hi)
            t_l = bm.verts.new(pl_d.lerp(pl_s, t_top))
            t_r = bm.verts.new(pr_d.lerp(pr_s, t_top))
        else:
            if u_sN1 <= u_s1 + 1e-4:
                u_s1, u_sN1 = 0.28, 0.72
            t_l = bm.verts.new(d[1].co.lerp(s_pair[0].co.lerp(s_pair[1].co, u_s1), t_top))
            t_r = bm.verts.new(d[-2].co.lerp(s_pair[0].co.lerp(s_pair[1].co, u_sN1), t_top))

        # 3 outer buffer quads: only +1 interior edge touches s_pair[0] and +1 touches s_pair[1]!
        _emit_f((d[0], d[1], t_l, s_pair[0]))
        _emit_f((d[-2], d[-1], s_pair[1], t_r))
        _emit_f((t_l, t_r, s_pair[1], s_pair[0]))

        def _tri_ok(va: Any, vb: Any, vc: Any) -> bool:
            e0 = vb.co - va.co
            e1 = vc.co - vb.co
            e2 = va.co - vc.co
            l0, l1, l2 = float(e0.length), float(e1.length), float(e2.length)
            if min(l0, l1, l2) < 1e-9:
                return False
            area2 = float(e0.cross(-e2).length)
            if area2 < 1e-12:
                return False
            # Aspect = longest_edge / altitude_to_longest <= 7.5 and min interior angle >= 17 deg
            max_e = max(l0, l1, l2)
            alt = area2 / max_e
            if (max_e / max(1e-12, alt)) > 7.5:
                return False
            a0 = math.acos(max(-1.0, min(1.0, float((-e2).dot(e0)) / (l2 * l0))))
            a1 = math.acos(max(-1.0, min(1.0, float((-e0).dot(e1)) / (l0 * l1))))
            a2 = math.acos(max(-1.0, min(1.0, float((-e1).dot(e2)) / (l1 * l2))))
            return min(a0, a1, a2) >= math.radians(17.0)

        cur_row = list(d[1:-1])
        if len(cur_row) - 1 <= 3:
            if (
                (len(cur_row) - 1 == 3)
                and thin_strip
                and (not pure_quad)
                and _tri_ok(cur_row[0], cur_row[1], t_l)
                and _tri_ok(cur_row[2], cur_row[3], t_r)
            ):
                _emit_f((cur_row[0], cur_row[1], t_l))
                _emit_f((cur_row[1], cur_row[2], t_r, t_l))
                _emit_f((cur_row[2], cur_row[3], t_r))
            elif (
                (len(cur_row) - 1 == 2)
                and thin_strip
                and (not pure_quad)
                and _tri_ok(cur_row[0], cur_row[1], t_l)
                and _tri_ok(cur_row[1], t_r, t_l)
                and _tri_ok(cur_row[1], cur_row[2], t_r)
            ):
                _emit_f((cur_row[0], cur_row[1], t_l))
                _emit_f((cur_row[1], t_r, t_l))
                _emit_f((cur_row[1], cur_row[2], t_r))
            else:
                _emit_single_row(cur_row, [t_l, t_r])
            return

        # Precompute exact 3:1 pyramid level counts `row_0 -> row_1 -> ... -> row_L (<=3 segs) -> [t_l, t_r]`
        level_k_verts: list[int] = []
        sim_n = len(cur_row) - 1
        for _ in range(5):
            if sim_n <= 3:
                break
            n_sub = max(1, sim_n - 2)
            k_v = max(2, int(math.ceil(n_sub / 3.0)) + 1)
            if ((n_sub - 1) % 2 == 0) and ((k_v - 1) % 2 == 0) and (k_v < n_sub):
                k_v += 1
            if k_v - 1 >= sim_n:
                k_v = max(2, sim_n - 1)
            level_k_verts.append(k_v)
            sim_n = k_v - 1

        # Geometric height weights (finer top rows get less vertical share, wider bottom rows get more!)
        n_bands = len(level_k_verts) + 1
        weights = [1.45 ** idx for idx in range(n_bands)]
        w_sum = sum(weights)
        cum_t = 0.0
        t_cur = 0.0

        for lv, k_verts in enumerate(level_k_verts):
            cum_t += weights[lv] / w_sum
            # Local interpolation step from `cur_row` (at t_cur) toward `[t_l, t_r]` (at 1.0)
            step_t = max(0.20, min(0.75, (cum_t - t_cur) / max(1e-6, 1.0 - t_cur)))
            t_cur = cum_t

            sub_d = cur_row[1:-1]
            du_cur = _arc_params(cur_row)
            u_m0 = _proj_u_on_seg(cur_row[1].co, t_l, t_r)
            u_m1 = _proj_u_on_seg(cur_row[-2].co, t_l, t_r)
            if u_m1 <= u_m0 + 1e-4:
                u_m0, u_m1 = du_cur[1], du_cur[-2]
            if u_m1 <= u_m0 + 1e-4:
                u_m0, u_m1 = 0.22, 0.78

            m_row: list[Any] = []
            for j in range(k_verts):
                frac = j / float(max(1, k_verts - 1))
                u_j_d = du_cur[1] + (du_cur[-2] - du_cur[1]) * frac
                u_j_t = u_m0 + (u_m1 - u_m0) * frac
                pd_j = _sample_poly(cur_row, du_cur, u_j_d)
                pt_j = t_l.co.lerp(t_r.co, u_j_t)
                m_row.append(bm.verts.new(pd_j.lerp(pt_j, step_t)))

            # Side cap quads keep `(cur_row[0], t_l)` and `(cur_row[-1], t_r)` strictly watertight!
            _emit_f((cur_row[0], cur_row[1], m_row[0], t_l))
            _emit_f((cur_row[-2], cur_row[-1], t_r, m_row[-1]))
            _emit_single_row(sub_d, m_row)
            cur_row = m_row

        if (
            (len(cur_row) - 1 == 3)
            and thin_strip
            and (not pure_quad)
            and _tri_ok(cur_row[0], cur_row[1], t_l)
            and _tri_ok(cur_row[2], cur_row[3], t_r)
        ):
            _emit_f((cur_row[0], cur_row[1], t_l))
            _emit_f((cur_row[1], cur_row[2], t_r, t_l))
            _emit_f((cur_row[2], cur_row[3], t_r))
        elif (
            (len(cur_row) - 1 == 2)
            and thin_strip
            and (not pure_quad)
            and _tri_ok(cur_row[0], cur_row[1], t_l)
            and _tri_ok(cur_row[1], t_r, t_l)
            and _tri_ok(cur_row[1], cur_row[2], t_r)
        ):
            _emit_f((cur_row[0], cur_row[1], t_l))
            _emit_f((cur_row[1], t_r, t_l))
            _emit_f((cur_row[1], cur_row[2], t_r))
        elif len(cur_row) - 1 <= 3:
            _emit_single_row(cur_row, [t_l, t_r])
        else:
            # Safety fallback if n_d > 300
            _emit_cascade_to_one(cur_row, [t_l, t_r], depth=depth + 1)

    n_dense = len(d_list) - 1
    n_sparse = len(s_list) - 1
    if n_dense <= 3 * n_sparse:
        _emit_single_row(d_list, s_list)
    elif n_sparse == 1:
        _emit_cascade_to_one(d_list, s_list, depth=0)
    else:
        di = 0
        for j in range(n_sparse):
            k_j = int(math.floor(((j + 1) * n_dense) / float(n_sparse))) - int(math.floor((j * n_dense) / float(n_sparse)))
            _emit_cascade_to_one(d_list[di : di + k_j + 1], s_list[j : j + 2], depth=0)
            di += k_j

    return created


def dissolve_redundant_coplanar_loops(
    bm: Any,
    *,
    coplanar_deg: float = 1.0,
    min_tri_angle_deg: float = 15.0,
    max_tri_aspect: float = 8.0,
    max_quad_aspect: float = 8.0,
    min_quad_angle_deg: float = 22.0,
    preserve_bay_boundaries: bool = True,
    max_boundary_valence: int = 6,
    max_incident_tris: int = 2,
    respect_uv_seams: bool = True,
    respect_materials: bool = True,
    preserve_sharp: bool = True,
    max_passes: int = 3,
) -> dict[str, Any]:
    """Collapse redundant coplanar edge loops & over-subdivided flat patches with rollback quality guards.

    - **Pass 1 (Zero-Tri Pure-Quad Strip / Ring Collapse):** Traces closed collinear coplanar loops
      (and open boundary-to-boundary coplanar strips) across quad grids and dissolves them cleanly
      with `use_verts=True` — while protecting structural bay-boundary supporting loops
      (`preserve_bay_boundaries=True`) and rejecting any merge that worsens quad 2D OBB aspect past
      `max_quad_aspect` or skews corner angles outside `[min_quad_angle_deg, 180 - min_quad_angle_deg]`.
    - **Pass 2 / 2B (Rollback-Guarded Planar Patch & 1-Ring Reduction):** Tests candidate re-meshing
      in an isolated temp BMesh and commits ONLY if it strictly reduces face/edge count with ZERO
      ngons, ZERO non-manifold edges, ZERO flipped normals, NEVER increases triangle count on quad
      panels, caps outer-ring valence `<= max_boundary_valence` (default `6`) and incident tris
      `<= max_incident_tris` (default `2`), and satisfies BOTH triangle (`min_tri_angle_deg`,
      `max_tri_aspect`) AND quad (`max_quad_aspect`, `min_quad_angle_deg`) quality gates.
    """
    bm.normal_update()
    faces_before = len(bm.faces)
    edges_before = len(bm.edges)
    verts_before = len(bm.verts)
    if faces_before < 2:
        return {
            "edges_dissolved": 0,
            "verts_dissolved": 0,
            "faces_before": faces_before,
            "faces_after": faces_before,
            "pass1_merges": 0,
            "pass2_patches": 0,
            "patches_rolled_back": 0,
        }

    coplanar_rad = math.radians(max(0.05, float(coplanar_deg)))
    cos_coplanar = math.cos(coplanar_rad)
    min_ang_rad = math.radians(max(1.0, float(min_tri_angle_deg)))
    max_asp = max(1.5, float(max_tri_aspect))
    max_q_asp = max(1.5, float(max_quad_aspect))
    min_q_ang_rad = math.radians(max(1.0, min(80.0, float(min_quad_angle_deg))))
    max_q_ang_rad = math.pi - min_q_ang_rad
    max_b_val = max(4, int(max_boundary_valence))
    max_inc_tris = max(0, int(max_incident_tris))
    uv_layers = list(bm.loops.layers.uv) if respect_uv_seams else []

    def _uv_continuous_across_edge(e: Any) -> bool:
        if not uv_layers:
            return True
        f0, f1 = e.link_faces[0], e.link_faces[1]
        for uvl in uv_layers:
            for v in e.verts:
                l0 = next((lp for lp in f0.loops if lp.vert == v), None)
                l1 = next((lp for lp in f1.loops if lp.vert == v), None)
                if l0 is None or l1 is None:
                    return False
                if (l0[uvl].uv - l1[uvl].uv).length > 1e-4:
                    return False
        return True

    def _is_coplanar_edge(e: Any) -> bool:
        if not e.is_valid or len(e.link_faces) != 2:
            return False
        if preserve_sharp and not e.smooth:
            return False
        if respect_uv_seams and e.seam:
            return False
        f0, f1 = e.link_faces[0], e.link_faces[1]
        if not f0.is_valid or not f1.is_valid:
            return False
        if respect_materials and f0.material_index != f1.material_index:
            return False
        if f0.normal.length < 1e-9 or f1.normal.length < 1e-9:
            return False
        if float(f0.normal.dot(f1.normal)) < cos_coplanar:
            return False
        if respect_uv_seams and not _uv_continuous_across_edge(e):
            return False
        return True

    def _edges_collinear_at(v: Any, e_a: Any, e_b: Any) -> bool:
        va = e_a.other_vert(v)
        vb = e_b.other_vert(v)
        if va is None or vb is None or va == vb:
            return False
        d1 = v.co - va.co
        d2 = vb.co - v.co
        l1, l2 = float(d1.length), float(d2.length)
        if l1 < 1e-9 or l2 < 1e-9:
            return False
        return float((d1 / l1).dot(d2 / l2)) >= cos_coplanar

    def _quad_obb_and_angles(
        p0: Any, p1: Any, p2: Any, p3: Any, ref_n: Any
    ) -> tuple[bool, float, float, float]:
        """Return `(strictly_convex_coplanar, obb_aspect, min_angle_rad, max_angle_rad)` for a quad."""
        pts = (p0, p1, p2, p3)
        edges_3d = (p1 - p0, p2 - p1, p3 - p2, p0 - p3)
        elens = [float(ev.length) for ev in edges_3d]
        if min(elens) < 1e-7:
            return (False, 1e9, 0.0, math.pi)
        for a, b, c in ((p0, p1, p2), (p0, p2, p3), (p1, p2, p3), (p1, p3, p0)):
            cr = (b - a).cross(c - a)
            ln = float(cr.length)
            if ln < 1e-12 or float((cr / ln).dot(ref_n)) < 0.985:
                return (False, 1e9, 0.0, math.pi)

        # All 4 interior corner angles
        min_a = math.pi
        max_a = 0.0
        for k in range(4):
            u_prev = (pts[(k - 1) % 4] - pts[k])
            u_next = (pts[(k + 1) % 4] - pts[k])
            lp, lnx = float(u_prev.length), float(u_next.length)
            if lp < 1e-9 or lnx < 1e-9:
                return (False, 1e9, 0.0, math.pi)
            cos_a = max(-1.0, min(1.0, float((u_prev / lp).dot(u_next / lnx))))
            ang = math.acos(cos_a)
            if ang < min_a:
                min_a = ang
            if ang > max_a:
                max_a = ang

        # Build orthonormal 2D basis in face plane perpendicular to ref_n
        ax_ref = Vector((1.0, 0.0, 0.0)) if abs(float(ref_n.x)) < 0.85 else Vector((0.0, 1.0, 0.0))
        bx = ref_n.cross(ax_ref)
        if bx.length < 1e-9:
            bx = ref_n.cross(Vector((0.0, 0.0, 1.0)))
        bx.normalize()
        by = ref_n.cross(bx).normalized()
        q2 = [(float((p - p0).dot(bx)), float((p - p0).dot(by))) for p in pts]

        # Exact rotating-calipers minimum-area 2D OBB over the 4 quad edge directions
        best_area = float("inf")
        best_ar = 1e9
        for k in range(4):
            ex = q2[(k + 1) % 4][0] - q2[k][0]
            ey = q2[(k + 1) % 4][1] - q2[k][1]
            el = math.hypot(ex, ey)
            if el < 1e-9:
                continue
            tx, ty = ex / el, ey / el
            nx2, ny2 = -ty, tx
            us = [px * tx + py * ty for px, py in q2]
            vs = [px * nx2 + py * ny2 for px, py in q2]
            du = max(us) - min(us)
            dv = max(vs) - min(vs)
            area_bb = du * dv
            if area_bb < best_area:
                best_area = area_bb
                short_s = min(du, dv)
                long_s = max(du, dv)
                best_ar = long_s / max(short_s, 1e-12)
        return (True, best_ar, min_a, max_a)

    def _step_across_vertex(v: Any, e_in: Any) -> tuple[str, Any | None]:
        """Return `('next', e_out)` for collinear valence-4 quad pass-through, `('boundary', None)` for
        collinear boundary valence-3 termination, or `('stop', None)` if unsafe to dissolve."""
        n_le = len(v.link_edges)
        n_lf = len(v.link_faces)
        if n_le == 3 and n_lf == 2:
            if not all(len(f.verts) == 4 for f in v.link_faces):
                return ("stop", None)
            rails = [e for e in v.link_edges if e != e_in]
            if len(rails) != 2 or not all(len(e.link_faces) == 1 for e in rails):
                return ("stop", None)
            if preserve_sharp and rails[0].smooth != rails[1].smooth:
                return ("stop", None)
            if respect_uv_seams and rails[0].seam != rails[1].seam:
                return ("stop", None)
            if not _edges_collinear_at(v, rails[0], rails[1]):
                return ("stop", None)
            return ("boundary", None)

        if n_le == 4 and n_lf == 4:
            if not all(len(f.verts) == 4 for f in v.link_faces):
                return ("stop", None)
            f_pair = set(e_in.link_faces)
            rails = [e for e in v.link_edges if e != e_in and any(f in f_pair for f in e.link_faces)]
            if len(rails) != 2:
                return ("stop", None)
            others = [e for e in v.link_edges if e != e_in and e not in rails]
            if len(others) != 1:
                return ("stop", None)
            e_out = others[0]
            if preserve_sharp and rails[0].smooth != rails[1].smooth:
                return ("stop", None)
            if respect_uv_seams and rails[0].seam != rails[1].seam:
                return ("stop", None)
            if not _edges_collinear_at(v, rails[0], rails[1]):
                return ("stop", None)
            if not _is_coplanar_edge(e_out):
                return ("stop", None)
            return ("next", e_out)

        return ("stop", None)

    def _is_bay_boundary_loop(loop_edges: list[Any], touched_verts: set[Any]) -> bool:
        """Detect structural bay-boundary vertical/horizontal supporting loops bounding cutout/pocket bays."""
        for e in loop_edges:
            for f in e.link_faces:
                if f.normal.length < 1e-9:
                    continue
                fn = f.normal.normalized()
                opp_vs = [v for v in f.verts if v not in touched_verts]
                if len(opp_vs) != 2:
                    continue
                e_opp = bm.edges.get((opp_vs[0], opp_vs[1]))
                opp_is_crease = (e_opp is not None) and (not _is_coplanar_edge(e_opp))
                for ov in opp_vs:
                    # 1. Anchors a concentric holding-loop v5 pole or density-transition pole (>=5 edges)
                    if len(ov.link_edges) >= 5:
                        return True
                    # 2. Borders a non-quad transition / cutout face
                    if any(len(nf.verts) != 4 for nf in ov.link_faces):
                        return True
                    # 3. Borders an interior recessed pocket / cutout / opening corner (val-4 with a
                    #    non-coplanar opposite edge AND another coplanar flat wall face beyond `f`)
                    if opp_is_crease and len(ov.link_edges) == 4:
                        copl_other = sum(
                            1
                            for nf in ov.link_faces
                            if nf != f and nf.normal.length > 1e-9 and float(nf.normal.normalized().dot(fn)) >= cos_coplanar
                        )
                        if copl_other >= 1:
                            return True
        return False

    def _trace_dissolvable_quad_loop(seed_e: Any) -> list[Any] | None:
        if not _is_coplanar_edge(seed_e):
            return None
        if not all(len(f.verts) == 4 for f in seed_e.link_faces):
            return None
        loop_edges: list[Any] = [seed_e]
        seen: set[Any] = {seed_e}

        # Walk forward from seed_e.verts[1]
        cur_e = seed_e
        cur_v = seed_e.verts[1]
        closed = False
        while True:
            kind, nxt_e = _step_across_vertex(cur_v, cur_e)
            if kind == "stop":
                return None
            if kind == "boundary":
                break
            if nxt_e == seed_e:
                closed = True
                break
            if nxt_e in seen or nxt_e is None:
                return None
            seen.add(nxt_e)
            loop_edges.append(nxt_e)
            cur_v = nxt_e.other_vert(cur_v)
            cur_e = nxt_e

        if not closed:
            # Walk backward from seed_e.verts[0]
            cur_e = seed_e
            cur_v = seed_e.verts[0]
            while True:
                kind, nxt_e = _step_across_vertex(cur_v, cur_e)
                if kind == "stop":
                    return None
                if kind == "boundary":
                    break
                if nxt_e in seen or nxt_e is None:
                    return None
                seen.add(nxt_e)
                loop_edges.append(nxt_e)
                cur_v = nxt_e.other_vert(cur_v)
                cur_e = nxt_e

        # Safety guard: never collapse a 2-segment tube ring into degenerate 2-edge faces
        # AND protect structural bay-boundary loops AND reject merges worsening quad OBB aspect!
        touched_verts = {v for e in loop_edges for v in e.verts}
        for v in touched_verts:
            rails = [e for e in v.link_edges if e not in seen]
            if len(rails) != 2:
                return None
            u0 = rails[0].other_vert(v)
            u1 = rails[1].other_vert(v)
            if u0 is None or u1 is None or u0 == u1:
                return None
            if any(e.other_vert(u0) == u1 for e in u0.link_edges):
                return None

        if preserve_bay_boundaries and _is_bay_boundary_loop(loop_edges, touched_verts):
            return None

        for e in loop_edges:
            if len(e.link_faces) != 2:
                return None
            f0, f1 = e.link_faces[0], e.link_faces[1]
            va, vb = e.verts[0], e.verts[1]
            vs0 = list(f0.verts)
            vs1 = list(f1.verts)
            if len(vs0) != 4 or len(vs1) != 4:
                return None
            rem0 = [v for v in vs0 if v != va and v != vb]
            rem1 = [v for v in vs1 if v != va and v != vb]
            if len(rem0) != 2 or len(rem1) != 2:
                return None
            ia = vs0.index(va)
            if vs0[(ia + 1) % 4] == vb:
                p1, p2 = vs0[(ia + 2) % 4], vs0[(ia + 3) % 4]
                ib1 = vs1.index(vb)
                if vs1[(ib1 + 1) % 4] != va:
                    return None
                q1, q2 = vs1[(ib1 + 2) % 4], vs1[(ib1 + 3) % 4]
                merged_cos = (p1.co, p2.co, q1.co, q2.co)
            else:
                ib = vs0.index(vb)
                if vs0[(ib + 1) % 4] != va:
                    return None
                p1, p2 = vs0[(ib + 2) % 4], vs0[(ib + 3) % 4]
                ia1 = vs1.index(va)
                if vs1[(ia1 + 1) % 4] != vb:
                    return None
                q1, q2 = vs1[(ia1 + 2) % 4], vs1[(ia1 + 3) % 4]
                merged_cos = (p1.co, p2.co, q1.co, q2.co)
            ref_n_e = f0.normal.normalized()
            m0, m1, m2, m3 = merged_cos
            m_ok, m_asp, m_min_a, m_max_a = _quad_obb_and_angles(m0, m1, m2, m3, ref_n_e)
            if not m_ok:
                return None
            _ok0, asp0, min_a0, max_a0 = _quad_obb_and_angles(vs0[0].co, vs0[1].co, vs0[2].co, vs0[3].co, ref_n_e)
            _ok1, asp1, min_a1, max_a1 = _quad_obb_and_angles(vs1[0].co, vs1[1].co, vs1[2].co, vs1[3].co, ref_n_e)
            prev_max_asp = max(asp0, asp1)
            prev_min_a = min(min_a0, min_a1)
            prev_max_a = max(max_a0, max_a1)
            if m_asp > max_q_asp and m_asp > prev_max_asp + 1e-3:
                return None
            if m_min_a < min_q_ang_rad and m_min_a < prev_min_a - 1e-3:
                return None
            if m_max_a > max_q_ang_rad and m_max_a > prev_max_a + 1e-3:
                return None
        return loop_edges

    def _tri_quality_ok(p0: Any, p1: Any, p2: Any, ref_n: Any) -> bool:
        e01 = p1 - p0
        e12 = p2 - p1
        e20 = p0 - p2
        l0, l1, l2 = float(e01.length), float(e12.length), float(e20.length)
        if min(l0, l1, l2) < 1e-7:
            return False
        cr = e01.cross(p2 - p0)
        area2 = float(cr.length)
        if area2 < 1e-12:
            return False
        if float((cr / area2).dot(ref_n)) < 0.985:
            return False
        max_e = max(l0, l1, l2)
        alt = area2 / max_e
        if (max_e / max(alt, 1e-12)) > max_asp:
            return False
        u01 = e01 / l0
        u12 = e12 / l1
        u20 = e20 / l2
        for d_val in (-float(u01.dot(u20)), -float(u12.dot(u01)), -float(u20.dot(u12))):
            ang = math.acos(max(-1.0, min(1.0, d_val)))
            if ang < min_ang_rad:
                return False
        return True

    def _face_quality_ok(f: Any, ref_n: Any) -> bool:
        nv = len(f.verts)
        if nv == 3:
            return _tri_quality_ok(f.verts[0].co, f.verts[1].co, f.verts[2].co, ref_n)
        if nv == 4:
            p0, p1, p2, p3 = (v.co for v in f.verts)
            ok_q, obb_asp, min_a, max_a = _quad_obb_and_angles(p0, p1, p2, p3, ref_n)
            if not ok_q:
                return False
            if obb_asp > max_q_asp:
                return False
            if min_a < min_q_ang_rad or max_a > max_q_ang_rad:
                return False
            return True
        return False

    pass1_merges = 0
    pass2_patches = 0
    patches_rolled_back = 0

    for _pass in range(max(1, int(max_passes))):
        changed_this_pass = False
        bm.normal_update()

        # --- PASS 1: Zero-triangle collinear coplanar quad-loop / strip collapse ---
        checked_edges: set[Any] = set()
        for e in list(bm.edges):
            if not e.is_valid or e in checked_edges:
                continue
            loop = _trace_dissolvable_quad_loop(e)
            if not loop:
                checked_edges.add(e)
                continue
            checked_edges.update(loop)
            rail_flags: list[tuple[Any, Any, bool, bool]] = []
            loop_set = set(loop)
            for v in {vv for ee in loop for vv in ee.verts}:
                rails = [re for re in v.link_edges if re not in loop_set]
                if len(rails) == 2:
                    rail_flags.append((rails[0].other_vert(v), rails[1].other_vert(v), rails[0].smooth, rails[0].seam))
            try:
                bmesh.ops.dissolve_edges(bm, edges=loop, use_verts=True, use_face_split=False)
                for u0, u1, sm, se in rail_flags:
                    if u0.is_valid and u1.is_valid:
                        merged_e = bm.edges.get((u0, u1))
                        if merged_e is not None:
                            merged_e.smooth = sm
                            merged_e.seam = se
                pass1_merges += 1
                changed_this_pass = True
            except Exception:
                continue

        # --- PASS 2: Rollback-guarded planar patch reduction ---
        bm.normal_update()
        bm.faces.index_update()
        visited_f: set[int] = set()
        patches: list[list[Any]] = []
        for f0 in list(bm.faces):
            if not f0.is_valid or f0.index in visited_f or f0.normal.length < 1e-9:
                continue
            seed_n = f0.normal.copy()
            comp: list[Any] = [f0]
            visited_f.add(f0.index)
            stack = [f0]
            while stack:
                cf = stack.pop()
                for e in cf.edges:
                    if not _is_coplanar_edge(e):
                        continue
                    nf = e.link_faces[0] if e.link_faces[1] == cf else e.link_faces[1]
                    if nf.index in visited_f:
                        continue
                    if float(nf.normal.dot(seed_n)) >= cos_coplanar:
                        visited_f.add(nf.index)
                        comp.append(nf)
                        stack.append(nf)
            if len(comp) >= 2:
                patches.append(comp)

        for comp in patches:
            if not all(f.is_valid for f in comp):
                continue
            comp_set = set(comp)
            orig_tris_comp = sum(1 for f in comp if len(f.verts) == 3)
            dir_edges: dict[Any, list[Any]] = {}
            n_boundary_edges = 0
            n_int_edges = 0
            orig_area = 0.0
            for f in comp:
                orig_area += float(f.calc_area())
                verts_f = list(f.verts)
                nf_v = len(verts_f)
                for k in range(nf_v):
                    va, vb = verts_f[k], verts_f[(k + 1) % nf_v]
                    e = bm.edges.get((va, vb))
                    if e is None:
                        continue
                    if all(lf in comp_set for lf in e.link_faces) and len(e.link_faces) == 2:
                        n_int_edges += 1
                    else:
                        dir_edges.setdefault(va, []).append(vb)
                        n_boundary_edges += 1
            n_int_edges //= 2
            if n_int_edges <= 0 or n_boundary_edges < 3:
                continue
            if any(len(nxts) != 1 for nxts in dir_edges.values()):
                continue
            start_v = next(iter(dir_edges))
            loop_vs: list[Any] = []
            cur = start_v
            ok_loop = True
            for _ in range(n_boundary_edges + 1):
                loop_vs.append(cur)
                nxt = dir_edges[cur][0]
                if nxt == start_v:
                    break
                cur = nxt
                if cur not in dir_edges:
                    ok_loop = False
                    break
            if not ok_loop or len(loop_vs) != n_boundary_edges or len(loop_vs) < 3:
                continue

            ref_n = comp[0].normal.normalized()
            mat_idx_p = comp[0].material_index
            smooth_p = comp[0].smooth

            bvert_uvs: dict[Any, list[tuple[float, float]]] = {}
            if uv_layers:
                for v in loop_vs:
                    uv_list_v: list[tuple[float, float]] = []
                    src_f = next((f for f in v.link_faces if f in comp_set), None)
                    src_lp = next((lp for lp in src_f.loops if lp.vert == v), None) if src_f is not None else None
                    for uvl in uv_layers:
                        if src_lp is not None:
                            u_c = src_lp[uvl].uv
                            uv_list_v.append((float(u_c.x), float(u_c.y)))
                        else:
                            uv_list_v.append((0.0, 0.0))
                    bvert_uvs[v] = uv_list_v

            bm_tmp = bmesh.new()
            try:
                tmp_vs = [bm_tmp.verts.new(v.co.copy()) for v in loop_vs]
                bm_tmp.verts.ensure_lookup_table()
                orig_map = {tv: ov for tv, ov in zip(tmp_vs, loop_vs)}
                f_ngon = bm_tmp.faces.new(tmp_vs)
                bm_tmp.normal_update()
                if len(tmp_vs) > 4:
                    bmesh.ops.triangulate(bm_tmp, faces=[f_ngon], quad_method="BEAUTY", ngon_method="BEAUTY")
                    bmesh.ops.join_triangles(
                        bm_tmp,
                        faces=list(bm_tmp.faces),
                        cmp_seam=False,
                        cmp_sharp=False,
                        cmp_uvs=False,
                        cmp_vcols=False,
                        cmp_materials=False,
                        angle_face_threshold=coplanar_rad,
                        angle_shape_threshold=math.radians(65.0),
                    )
                bm_tmp.normal_update()

                new_faces_tmp = list(bm_tmp.faces)
                new_int_edges = sum(1 for te in bm_tmp.edges if len(te.link_faces) == 2)
                new_tris_comp = sum(1 for tf in new_faces_tmp if len(tf.verts) == 3)
                cand_ok = (
                    len(new_faces_tmp) > 0
                    and len(new_faces_tmp) < len(comp)
                    and new_int_edges < n_int_edges
                    and new_tris_comp <= orig_tris_comp  # NEVER increase triangle count on quad panels!
                    and all(len(te.link_faces) <= 2 for te in bm_tmp.edges)
                    and all(_face_quality_ok(tf, ref_n) for tf in new_faces_tmp)
                )
                if cand_ok:
                    cand_area = sum(float(tf.calc_area()) for tf in new_faces_tmp)
                    if abs(cand_area - orig_area) > max(1e-8, 0.002 * orig_area):
                        cand_ok = False
                if cand_ok:
                    # Enforce outer-ring valence ceiling `<= max_boundary_valence` AND incident tris `<= max_incident_tris`!
                    for tv, ov in orig_map.items():
                        added_deg = max(0, len(tv.link_edges) - 2)
                        removed_deg = sum(
                            1
                            for oe in ov.link_edges
                            if len(oe.link_faces) == 2 and all(lf in comp_set for lf in oe.link_faces)
                        )
                        new_val = len(ov.link_edges) - removed_deg + added_deg
                        if new_val > max_b_val and new_val > len(ov.link_edges):
                            cand_ok = False
                            break
                        new_tris_v = sum(1 for tf in tv.link_faces if len(tf.verts) == 3)
                        if new_tris_v > 0:
                            ext_tris_v = sum(
                                1 for of in ov.link_faces if (of not in comp_set) and len(of.verts) == 3
                            )
                            if (ext_tris_v + new_tris_v) > max_inc_tris:
                                cand_ok = False
                                break
                if cand_ok:
                    for te in bm_tmp.edges:
                        if len(te.link_faces) == 2:
                            o0, o1 = orig_map[te.verts[0]], orig_map[te.verts[1]]
                            if bm.edges.get((o0, o1)) is not None:
                                cand_ok = False
                                break

                if not cand_ok:
                    patches_rolled_back += 1
                    continue

                new_face_vlists = [[orig_map[tv] for tv in tf.verts] for tf in new_faces_tmp]
                int_edges = [
                    e
                    for e in {ee for f in comp for ee in f.edges}
                    if all(lf in comp_set for lf in e.link_faces)
                ]
                int_verts = [
                    v
                    for v in {vv for f in comp for vv in f.verts}
                    if all(lf in comp_set for lf in v.link_faces)
                ]
                bmesh.ops.delete(bm, geom=comp, context="FACES_ONLY")
                for ie in int_edges:
                    if ie.is_valid and not ie.link_faces:
                        bm.edges.remove(ie)
                for iv in int_verts:
                    if iv.is_valid and not iv.link_faces and not iv.link_edges:
                        bm.verts.remove(iv)
                for vlist in new_face_vlists:
                    nf = bm.faces.new(vlist)
                    nf.material_index = mat_idx_p
                    nf.smooth = smooth_p
                    if uv_layers:
                        for lp in nf.loops:
                            uvs_v = bvert_uvs.get(lp.vert)
                            if uvs_v is not None:
                                for uvl, uv_xy in zip(uv_layers, uvs_v):
                                    lp[uvl].uv = uv_xy
                pass2_patches += 1
                changed_this_pass = True
            except Exception:
                patches_rolled_back += 1
            finally:
                bm_tmp.free()

        # --- PASS 2B: Rollback-guarded strictly-interior coplanar vertex 1-ring collapse ---
        bm.normal_update()
        for v in list(bm.verts):
            if not v.is_valid or len(v.link_faces) < 2 or len(v.link_edges) < 2:
                continue
            if not all(_is_coplanar_edge(e) for e in v.link_edges):
                continue
            ring_faces = list(v.link_faces)
            ref_n = ring_faces[0].normal
            if ref_n.length < 1e-9:
                continue
            ref_n = ref_n.normalized()
            if not all(f.normal.length > 1e-9 and float(f.normal.dot(ref_n)) >= cos_coplanar for f in ring_faces):
                continue
            mat_idx_v = ring_faces[0].material_index
            smooth_v = ring_faces[0].smooth
            if respect_materials and any(f.material_index != mat_idx_v for f in ring_faces):
                continue

            ring_set = set(ring_faces)
            orig_tris_v = sum(1 for f in ring_faces if len(f.verts) == 3)
            orig_area_v = sum(float(f.calc_area()) for f in ring_faces)
            orig_int_e_v = len(v.link_edges)

            dir_e: dict[Any, list[Any]] = {}
            n_be = 0
            for f in ring_faces:
                vf = list(f.verts)
                nf_v = len(vf)
                for k in range(nf_v):
                    va, vb = vf[k], vf[(k + 1) % nf_v]
                    if va == v or vb == v:
                        continue
                    dir_e.setdefault(va, []).append(vb)
                    n_be += 1
            if n_be < 3 or any(len(nxts) != 1 for nxts in dir_e.values()):
                continue
            sv0 = next(iter(dir_e))
            r_loop: list[Any] = []
            cur_r = sv0
            ok_r = True
            for _ in range(n_be + 1):
                r_loop.append(cur_r)
                nxt_r = dir_e[cur_r][0]
                if nxt_r == sv0:
                    break
                cur_r = nxt_r
                if cur_r not in dir_e:
                    ok_r = False
                    break
            if not ok_r or len(r_loop) != n_be or len(r_loop) < 3:
                continue

            rv_uvs: dict[Any, list[tuple[float, float]]] = {}
            if uv_layers:
                for rv in r_loop:
                    sf = next((f for f in rv.link_faces if f in ring_set), None)
                    slp = next((lp for lp in sf.loops if lp.vert == rv), None) if sf is not None else None
                    rv_uvs[rv] = [
                        (float(slp[uvl].uv.x), float(slp[uvl].uv.y)) if slp is not None else (0.0, 0.0)
                        for uvl in uv_layers
                    ]

            bm_tmp = bmesh.new()
            try:
                tvs = [bm_tmp.verts.new(rv.co.copy()) for rv in r_loop]
                bm_tmp.verts.ensure_lookup_table()
                omap = {tv: ov for tv, ov in zip(tvs, r_loop)}
                f_ng = bm_tmp.faces.new(tvs)
                bm_tmp.normal_update()
                if len(tvs) > 4:
                    bmesh.ops.triangulate(bm_tmp, faces=[f_ng], quad_method="BEAUTY", ngon_method="BEAUTY")
                    bmesh.ops.join_triangles(
                        bm_tmp,
                        faces=list(bm_tmp.faces),
                        cmp_seam=False,
                        cmp_sharp=False,
                        cmp_uvs=False,
                        cmp_vcols=False,
                        cmp_materials=False,
                        angle_face_threshold=coplanar_rad,
                        angle_shape_threshold=math.radians(65.0),
                    )
                bm_tmp.normal_update()
                new_fs = list(bm_tmp.faces)
                new_ie = sum(1 for te in bm_tmp.edges if len(te.link_faces) == 2)
                new_tris_r = sum(1 for tf in new_fs if len(tf.verts) == 3)
                ok_v = (
                    len(new_fs) > 0
                    and new_ie < orig_int_e_v
                    and new_tris_r <= orig_tris_v  # NEVER increase triangle count on quad panels!
                    and all(len(te.link_faces) <= 2 for te in bm_tmp.edges)
                    and all(_face_quality_ok(tf, ref_n) for tf in new_fs)
                )
                if ok_v:
                    c_area = sum(float(tf.calc_area()) for tf in new_fs)
                    if abs(c_area - orig_area_v) > max(1e-8, 0.002 * orig_area_v):
                        ok_v = False
                if ok_v:
                    # Enforce tightened outer-ring valence <= max_boundary_valence & incident tris <= max_incident_tris!
                    for tv, ov in omap.items():
                        added_deg = max(0, len(tv.link_edges) - 2)
                        removed_deg = sum(1 for oe in ov.link_edges if oe.other_vert(ov) == v)
                        new_val = len(ov.link_edges) - removed_deg + added_deg
                        if new_val > max_b_val and new_val > len(ov.link_edges):
                            ok_v = False
                            break
                        new_tris_ov = sum(1 for tf in tv.link_faces if len(tf.verts) == 3)
                        if new_tris_ov > 0:
                            ext_tris_ov = sum(
                                1 for of in ov.link_faces if (of not in ring_set) and len(of.verts) == 3
                            )
                            if (ext_tris_ov + new_tris_ov) > max_inc_tris:
                                ok_v = False
                                break
                if ok_v:
                    for te in bm_tmp.edges:
                        if len(te.link_faces) == 2:
                            o0, o1 = omap[te.verts[0]], omap[te.verts[1]]
                            if bm.edges.get((o0, o1)) is not None:
                                ok_v = False
                                break
                if not ok_v:
                    patches_rolled_back += 1
                    continue

                vlists = [[omap[tv] for tv in tf.verts] for tf in new_fs]
                ring_int_edges = [
                    e
                    for e in list(v.link_edges)
                    if all(lf in ring_set for lf in e.link_faces)
                ]
                bmesh.ops.delete(bm, geom=ring_faces, context="FACES_ONLY")
                for ie in ring_int_edges:
                    if ie.is_valid and not ie.link_faces:
                        bm.edges.remove(ie)
                if v.is_valid and not v.link_faces and not v.link_edges:
                    bm.verts.remove(v)
                for vl in vlists:
                    nf = bm.faces.new(vl)
                    nf.material_index = mat_idx_v
                    nf.smooth = smooth_v
                    if uv_layers:
                        for lp in nf.loops:
                            uvs_r = rv_uvs.get(lp.vert)
                            if uvs_r is not None:
                                for uvl, uxy in zip(uv_layers, uvs_r):
                                    lp[uvl].uv = uxy
                pass2_patches += 1
                changed_this_pass = True
            except Exception:
                patches_rolled_back += 1
            finally:
                bm_tmp.free()

        if not changed_this_pass:
            break

    bm.normal_update()
    faces_after = len(bm.faces)
    edges_after = len(bm.edges)
    verts_after = len(bm.verts)
    return {
        "edges_dissolved": max(0, edges_before - edges_after),
        "verts_dissolved": max(0, verts_before - verts_after),
        "faces_before": faces_before,
        "faces_after": faces_after,
        "pass1_merges": pass1_merges,
        "pass2_patches": pass2_patches,
        "patches_rolled_back": patches_rolled_back,
    }


def subdivide_elongated_coplanar_quads(
    bm: Any,
    *,
    max_quad_aspect: float = 8.0,
    coplanar_deg: float = 2.5,
    max_cuts_per_edge: int = 24,
    max_passes: int = 12,
    uv_name: str = "UVMap",
) -> int:
    """Insert evenly-spaced pure-quad cross-loops across tall/narrow coplanar quad strips whose 2D OBB
    aspect exceeds `max_quad_aspect` (e.g. architectural jamb/mullion/frame/wall bands), keeping all
    remaining coplanar quads `<= max_quad_aspect` with ZERO T-junctions and ZERO n-gons."""
    if bm is None or len(bm.faces) == 0:
        return 0
    max_ar = max(2.0, float(max_quad_aspect))
    cos_cop = math.cos(math.radians(max(0.1, float(coplanar_deg))))
    max_cuts = max(1, int(max_cuts_per_edge))
    total_rings_cut = 0

    def _quad_obb_ar(f: Any) -> tuple[float, Any | None, Any | None]:
        """Return `(obb_aspect, long_e0, long_e1)` for a quad face `f`."""
        if len(f.verts) != 4 or f.normal.length < 1e-8:
            return 1.0, None, None
        n = f.normal.normalized()
        ax_ref = Vector((1.0, 0.0, 0.0)) if abs(float(n.x)) < 0.85 else Vector((0.0, 1.0, 0.0))
        bx = n.cross(ax_ref)
        if bx.length < 1e-9:
            bx = n.cross(Vector((0.0, 0.0, 1.0)))
        bx.normalize()
        by = n.cross(bx).normalized()
        p0 = f.verts[0].co
        q2 = [(float((v.co - p0).dot(bx)), float((v.co - p0).dot(by))) for v in f.verts]
        best_area = float("inf")
        best_ar = 1.0
        for k in range(4):
            ex = q2[(k + 1) % 4][0] - q2[k][0]
            ey = q2[(k + 1) % 4][1] - q2[k][1]
            el = math.hypot(ex, ey)
            if el < 1e-9:
                continue
            tx, ty = ex / el, ey / el
            nx2, ny2 = -ty, tx
            us = [px * tx + py * ty for px, py in q2]
            vs = [px * nx2 + py * ny2 for px, py in q2]
            du = max(us) - min(us)
            dv = max(vs) - min(vs)
            a_bb = du * dv
            if a_bb < best_area:
                best_area = a_bb
                best_ar = max(du, dv) / max(min(du, dv), 1e-12)
        cyc_e = [lp.edge for lp in f.loops]
        l02 = float(cyc_e[0].calc_length()) + float(cyc_e[2].calc_length())
        l13 = float(cyc_e[1].calc_length()) + float(cyc_e[3].calc_length())
        if l02 >= l13:
            return best_ar, cyc_e[0], cyc_e[2]
        return best_ar, cyc_e[1], cyc_e[3]

    def _has_coplanar_long_edge(f: Any) -> bool:
        elens = [float(e.calc_length()) for e in f.edges]
        mx = max(elens) if elens else 0.0
        if mx < 1e-9 or f.normal.length < 1e-8:
            return False
        fn = f.normal.normalized()
        for e, el in zip(f.edges, elens):
            if el < 0.35 * mx or len(e.link_faces) != 2:
                continue
            other = e.link_faces[0] if e.link_faces[1] is f else e.link_faces[1]
            if other.normal.length > 1e-8 and float(fn.dot(other.normal.normalized())) >= cos_cop:
                return True
        return False

    def _opposite_edge_in_quad(f: Any, e: Any) -> Any | None:
        if len(f.verts) != 4:
            return None
        cyc = [lp.edge for lp in f.loops]
        for idx_c, ec in enumerate(cyc):
            if ec is e:
                return cyc[(idx_c + 2) % 4]
        return None

    for _pass in range(max(1, int(max_passes))):
        bm.normal_update()
        # Collect elongated coplanar quads and group them into closed/full quad-edge rings
        seed_targets: list[tuple[float, Any, Any]] = []
        for f in bm.faces:
            if not f.is_valid or len(f.verts) != 4:
                continue
            ar, ea, eb = _quad_obb_ar(f)
            if ar > max_ar and ea is not None and _has_coplanar_long_edge(f):
                seed_targets.append((ar, f, ea))
        if not seed_targets:
            break
        seed_targets.sort(key=lambda item: -item[0])

        visited_edges: set[Any] = set()
        rings_to_cut: list[tuple[list[Any], int]] = []

        for ar_seed, _f_seed, e_seed in seed_targets:
            if e_seed in visited_edges or not e_seed.is_valid:
                continue
            # Walk full parallel quad edge ring from e_seed
            ring_edges: set[Any] = {e_seed}
            stack = [e_seed]
            ring_valid = True
            while stack:
                cur_e = stack.pop()
                for nf in cur_e.link_faces:
                    if len(nf.verts) != 4:
                        ring_valid = False
                        continue
                    opp = _opposite_edge_in_quad(nf, cur_e)
                    if opp is not None and opp not in ring_edges:
                        ring_edges.add(opp)
                        stack.append(opp)
            visited_edges.update(ring_edges)
            if not ring_valid or not ring_edges:
                continue

            # Determine worst elongated coplanar aspect strictly along this ring's cut direction
            ring_faces = {nf for re in ring_edges for nf in re.link_faces if nf.is_valid and len(nf.verts) == 4}
            worst_ar_dir = 0.0
            for rf in ring_faces:
                ar_r, la, lb = _quad_obb_ar(rf)
                if ar_r > max_ar and (la in ring_edges or lb in ring_edges) and _has_coplanar_long_edge(rf):
                    if ar_r > worst_ar_dir:
                        worst_ar_dir = ar_r
            if worst_ar_dir <= max_ar:
                continue
            cuts = min(max_cuts, max(1, int(math.ceil(worst_ar_dir / max_ar)) - 1))
            rings_to_cut.append((list(ring_edges), cuts))

        if not rings_to_cut:
            break

        # Subdivide one ring per pass (or disjoint rings) so handles stay valid
        cut_any = False
        used_ring_faces: set[Any] = set()
        for r_edges, n_cuts in rings_to_cut:
            valid_re = [e for e in r_edges if e.is_valid]
            if not valid_re:
                continue
            r_faces = {nf for e in valid_re for nf in e.link_faces}
            if r_faces & used_ring_faces:
                continue
            used_ring_faces.update(r_faces)
            bmesh.ops.subdivide_edges(bm, edges=valid_re, cuts=int(n_cuts), use_grid_fill=True)
            total_rings_cut += 1
            cut_any = True
        if not cut_any:
            break

    if total_rings_cut > 0:
        bm.normal_update()
        _apply_uv_rect_to_faces(bm, list(bm.faces), uv_name)
    return total_rings_cut
