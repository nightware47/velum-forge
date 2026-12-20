"""Structured quad-flow BMesh primitives, RMF tubes, frames & botanicals (`vflib._quadflow.primitives`)."""
from __future__ import annotations

import inspect
import math
import os
import sys
from typing import Any, Callable, Sequence

from ._core import (
    BVHTree,
    Euler,
    Matrix,
    Vector,
    _active_tier,
    _apply_uv_rect_to_faces,
    _facing_basis,
    _island_signed_volume,
    bmesh,
    bpy,
    core,
    detail,
    ensure_all_islands_outward,
)


def add_box(bm, center, size, mat_idx=0, rot_euler=None, *, bevel=0.0, bevel_segments=None):
    """Append an axis-aligned (or rotated) quad box centered at `center` (optionally micro-beveled)."""
    sx, sy, sz = (max(float(c), 1e-4) for c in size)
    b_segs = max(1, int(bevel_segments)) if bevel_segments is not None else _active_tier().resolve_segs("bevel")
    mat_s = Matrix.Diagonal((sx, sy, sz, 1.0))
    mat_r = Euler(rot_euler, "XYZ").to_matrix().to_4x4() if rot_euler is not None else Matrix.Identity(4)
    mat_t = Matrix.Translation(Vector(center))
    xf = mat_t @ mat_r @ mat_s
    ret = bmesh.ops.create_cube(bm, size=1.0, matrix=xf)
    verts = set(ret["verts"])
    if bevel > 0.0:
        b_amt = min(float(bevel), min(sx, sy, sz) * 0.24)
        if b_amt > 1e-6:
            edges = [e for e in bm.edges if e.verts[0] in verts and e.verts[1] in verts]
            res = bmesh.ops.bevel(
                bm,
                geom=edges,
                offset=b_amt,
                offset_type="OFFSET",
                segments=b_segs,
                profile=0.5,
                affect="EDGES",
            )
            verts.update(res.get("verts", []))
    faces = [f for f in bm.faces if all(v in verts for v in f.verts)]
    for f in faces:
        f.material_index = mat_idx
    _apply_uv_rect_to_faces(bm, faces)
    return list(verts)


def add_box_bounds(bm, xmin, xmax, ymin, ymax, zmin, zmax, mat_idx=0, *, bevel=0.0, bevel_segments=None):
    """Append an axis-aligned box spanning explicit min/max bounds (optionally micro-beveled)."""
    cx = 0.5 * (xmin + xmax)
    cy = 0.5 * (ymin + ymax)
    cz = 0.5 * (zmin + zmax)
    return add_box(
        bm,
        (cx, cy, cz),
        (abs(xmax - xmin), abs(ymax - ymin), abs(zmax - zmin)),
        mat_idx=mat_idx,
        bevel=bevel,
        bevel_segments=bevel_segments,
    )


def add_quad_grid_box(bm, center, size, segs=(4, 4, 2), radius=0.0, mat_idx=0, rot_euler=None):
    """Build a subdivided all-quad box (ideal for beveled upholstery, seats, cushions, panels)."""
    sx, sy, sz = size
    nx, ny, nz = max(1, int(segs[0])), max(1, int(segs[1])), max(1, int(segs[2]))
    # Sample surface grid per axis with smooth corner beveling if radius > 0
    b2 = bmesh.new()
    bmesh.ops.create_cube(b2, size=1.0)
    for v in b2.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    cuts = max(nx, ny, nz) - 1
    if cuts > 0:
        bmesh.ops.subdivide_edges(b2, edges=list(b2.edges), cuts=cuts, use_grid_fill=True)
    if radius > 0.0:
        hx, hy, hz = 0.5 * sx, 0.5 * sy, 0.5 * sz
        r = min(radius, hx * 0.45, hy * 0.45, hz * 0.45)
        ix, iy, iz = max(1e-5, hx - r), max(1e-5, hy - r), max(1e-5, hz - r)
        for v in b2.verts:
            cx_v = max(-ix, min(ix, v.co.x))
            cy_v = max(-iy, min(iy, v.co.y))
            cz_v = max(-iz, min(iz, v.co.z))
            dv = Vector((v.co.x - cx_v, v.co.y - cy_v, v.co.z - cz_v))
            if dv.length > 1e-6:
                dv = dv.normalized() * r
                v.co = Vector((cx_v, cy_v, cz_v)) + dv
    m_rot = Euler(rot_euler, "XYZ").to_matrix() if rot_euler else Matrix.Identity(3)
    cvec = Vector(center)
    vmap = {}
    created_faces = []
    for v in b2.verts:
        nv = bm.verts.new((m_rot @ v.co) + cvec)
        vmap[v.index] = nv
    for f in b2.faces:
        nf = bm.faces.new([vmap[v.index] for v in f.verts])
        nf.material_index = mat_idx
        created_faces.append(nf)
    b2.free()
    _apply_uv_rect_to_faces(bm, created_faces)
    return list(vmap.values())


def add_cylinder(bm, p0, p1, r0, r1=None, segs=None, mat_idx=0, cap=True):
    """Append a tapered cylinder/frustum between `p0` and `p1`."""
    segs = max(3, int(segs)) if segs is not None else _active_tier().resolve_segs("hero")
    if r1 is None:
        r1 = r0
    a = Vector(p0)
    b = Vector(p1)
    axis = b - a
    if axis.length < 1e-7:
        return []
    zdir = axis.normalized()
    ref = Vector((1, 0, 0)) if abs(zdir.z) > 0.92 else Vector((0, 0, 1))
    xdir = ref.cross(zdir).normalized()
    ydir = zdir.cross(xdir).normalized()

    ring0, ring1 = [], []
    for k in range(segs):
        ang = 2.0 * math.pi * k / segs
        ca, sa = math.cos(ang), math.sin(ang)
        dir_r = xdir * ca + ydir * sa
        ring0.append(bm.verts.new(a + dir_r * r0))
        ring1.append(bm.verts.new(b + dir_r * r1))

    created = []
    for k in range(segs):
        kn = (k + 1) % segs
        created.append(bm.faces.new([ring0[k], ring0[kn], ring1[kn], ring1[k]]))
    if cap:
        if r0 > 1e-6:
            if segs == 3:
                created.append(bm.faces.new(list(reversed(ring0))))
            elif segs == 4:
                created.append(bm.faces.new(list(reversed(ring0))))
            else:
                c0 = bm.verts.new(a)
                for k in range(segs):
                    kn = (k + 1) % segs
                    created.append(bm.faces.new([c0, ring0[kn], ring0[k]]))
        if r1 > 1e-6:
            if segs == 3:
                created.append(bm.faces.new(ring1))
            elif segs == 4:
                created.append(bm.faces.new(ring1))
            else:
                c1 = bm.verts.new(b)
                for k in range(segs):
                    kn = (k + 1) % segs
                    created.append(bm.faces.new([c1, ring1[k], ring1[kn]]))
    for f in created:
        f.material_index = mat_idx
    _apply_uv_rect_to_faces(bm, created)
    return ring0 + ring1


def add_closed_tube(bm, pts, r, segs=None, mat_idx=0):
    """Closed circumferential loop tube using parallel-transport framing (zero twist)."""
    return add_spline_tube(bm, pts, r, segs=segs, mat_idx=mat_idx, closed=True)


def add_lofted_tube(bm, rings, cap_a, cap_b, mat_idx=0):
    """Closed S^2 manifold lofted tube through arbitrary cross-section `rings` with apex end-caps.

    Ideal for sculpted waterfall seat cushions, reclined S-curved channel-tufted bolsters,
    padded armrests, and organic curved upholstery (zero boxy brick corners). Automatically
    enforces positive outward signed volume on the created shell.
    """
    if not rings or len(rings[0]) < 3:
        return []
    va = bm.verts.new(Vector(cap_a))
    vr = [[bm.verts.new(Vector(p)) for p in r] for r in rings]
    vb = bm.verts.new(Vector(cap_b))
    nc = len(vr[0])
    created = []
    for j in range(nc):
        jn = (j + 1) % nc
        created.append(bm.faces.new((va, vr[0][jn], vr[0][j])))
    for i in range(len(vr) - 1):
        for j in range(nc):
            jn = (j + 1) % nc
            created.append(bm.faces.new((vr[i][j], vr[i][jn], vr[i + 1][jn], vr[i + 1][j])))
    for j in range(nc):
        jn = (j + 1) % nc
        created.append(bm.faces.new((vr[-1][j], vr[-1][jn], vb)))
    if _island_signed_volume(bm.verts, created) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created)
    for f in created:
        f.material_index = mat_idx
        f.normal_update()
    _apply_uv_rect_to_faces(bm, created)
    return [va, vb] + [v for rg in vr for v in rg]


def add_torus_ring(bm, center, major_r, minor_r, major_segs=None, minor_segs=None,
                   axis=(0, 0, 1), mat_idx=0):
    """Zero-twist analytical torus ring aligned to `axis`."""
    tier = _active_tier()
    major_segs = max(6, int(major_segs)) if major_segs is not None else tier.resolve_segs("hero")
    minor_segs = max(4, int(minor_segs)) if minor_segs is not None else tier.resolve_segs("minor")
    zdir = Vector(axis).normalized()
    ref = Vector((1, 0, 0)) if abs(zdir.z) > 0.92 else Vector((0, 0, 1))
    xdir = ref.cross(zdir).normalized()
    ydir = zdir.cross(xdir).normalized()
    c = Vector(center)
    rings = []
    for i in range(major_segs):
        theta = 2.0 * math.pi * i / major_segs
        radial = xdir * math.cos(theta) + ydir * math.sin(theta)
        rc = c + radial * major_r
        ring = []
        for j in range(minor_segs):
            phi = 2.0 * math.pi * j / minor_segs
            pt = rc + (radial * math.cos(phi) + zdir * math.sin(phi)) * minor_r
            ring.append(bm.verts.new(pt))
        rings.append(ring)
    created = []
    for i in range(major_segs):
        inext = (i + 1) % major_segs
        for j in range(minor_segs):
            jnext = (j + 1) % minor_segs
            f = bm.faces.new([rings[i][j], rings[inext][j], rings[inext][jnext], rings[i][jnext]])
            f.material_index = mat_idx
            created.append(f)
    _apply_uv_rect_to_faces(bm, created)
    return [v for rg in rings for v in rg]


def _dedupe_polyline(pvecs, rlist, closed=False, eps=1e-6):
    """Remove consecutive near-coincident points while preserving radii."""
    out_p, out_r = [], []
    for p, r in zip(pvecs, rlist):
        if not out_p or (p - out_p[-1]).length > eps:
            out_p.append(p.copy())
            out_r.append(float(r))
    if closed and len(out_p) > 2 and (out_p[-1] - out_p[0]).length <= eps:
        out_p.pop()
        out_r.pop()
    return out_p, out_r


def _centripetal_cr_eval(p0, p1, p2, p3, u, alpha=0.5):
    """Evaluate Centripetal Catmull-Rom (`alpha=0.5`, Yuksel 2011) via Barry-Goldman recursion."""
    dt0 = max((p1 - p0).length ** alpha, 1e-6)
    dt1 = max((p2 - p1).length ** alpha, 1e-6)
    dt2 = max((p3 - p2).length ** alpha, 1e-6)
    t0 = 0.0
    t1 = dt0
    t2 = t1 + dt1
    t3 = t2 + dt2
    t = t1 + u * (t2 - t1)

    a1 = ((t1 - t) / (t1 - t0)) * p0 + ((t - t0) / (t1 - t0)) * p1
    a2 = ((t2 - t) / (t2 - t1)) * p1 + ((t - t1) / (t2 - t1)) * p2
    a3 = ((t3 - t) / (t3 - t2)) * p2 + ((t - t2) / (t3 - t2)) * p3

    b1 = ((t2 - t) / (t2 - t0)) * a1 + ((t - t0) / (t2 - t0)) * a2
    b2 = ((t3 - t) / (t3 - t1)) * a2 + ((t - t1) / (t3 - t1)) * a3
    return ((t2 - t) / (t2 - t1)) * b1 + ((t - t1) / (t2 - t1)) * b2


def _catmull_rom_spline(pvecs, rlist, substeps, closed=False, alpha=0.5):
    """Interpolate control points & radii using Centripetal Catmull-Rom (`alpha=0.5`)."""
    sub = max(1, int(substeps))
    pvecs, rlist = _dedupe_polyline(pvecs, rlist, closed=closed)
    if sub <= 1 or len(pvecs) < 2:
        return list(pvecs), list(rlist)
    if closed and len(pvecs) >= 3:
        m = len(pvecs)
        out_p, out_r = [], []
        for i in range(m):
            p0, p1, p2, p3 = pvecs[(i - 1) % m], pvecs[i], pvecs[(i + 1) % m], pvecs[(i + 2) % m]
            r1, r2 = rlist[i], rlist[(i + 1) % m]
            for s in range(sub):
                u = s / sub
                out_p.append(_centripetal_cr_eval(p0, p1, p2, p3, u, alpha=alpha))
                out_r.append(r1 + (r2 - r1) * u)
        return out_p, out_r

    ext_p = [pvecs[0] + (pvecs[0] - pvecs[1])] + list(pvecs) + [pvecs[-1] + (pvecs[-1] - pvecs[-2])]
    ext_r = [rlist[0]] + list(rlist) + [rlist[-1]]
    out_p, out_r = [], []
    for i in range(1, len(ext_p) - 2):
        p0, p1, p2, p3 = ext_p[i - 1], ext_p[i], ext_p[i + 1], ext_p[i + 2]
        r1, r2 = ext_r[i], ext_r[i + 1]
        n_s = sub if i < len(ext_p) - 3 else sub + 1
        for s in range(n_s):
            u = s / sub
            out_p.append(_centripetal_cr_eval(p0, p1, p2, p3, u, alpha=alpha))
            out_r.append(r1 + (r2 - r1) * u)
    return out_p, out_r


def _fillet_3d_polyline(pvecs, rlist, fillet_radius, arc_segs=8, closed=False):
    """Replace polyline bends with exact G1 tangent circular arcs of radius `fillet_radius`."""
    pvecs, rlist = _dedupe_polyline(pvecs, rlist, closed=closed)
    n = len(pvecs)
    if n < 3 or fillet_radius <= 1e-6:
        return pvecs, rlist
    segs = max(2, int(arc_segs))
    out_p, out_r = [], []
    indices = range(n) if closed else range(1, n - 1)
    if not closed:
        out_p.append(pvecs[0].copy())
        out_r.append(rlist[0])
    for i in indices:
        p_prev = pvecs[(i - 1) % n]
        p_curr = pvecs[i]
        p_next = pvecs[(i + 1) % n]
        v_in = p_prev - p_curr
        v_out = p_next - p_curr
        l_in, l_out = v_in.length, v_out.length
        if l_in < 1e-6 or l_out < 1e-6:
            out_p.append(p_curr.copy())
            out_r.append(rlist[i])
            continue
        u_in = v_in / l_in
        u_out = v_out / l_out
        cos_ang = max(-1.0, min(1.0, u_in.dot(u_out)))
        ang = math.acos(cos_ang)
        if ang < 1e-3 or abs(math.pi - ang) < 1e-3:
            out_p.append(p_curr.copy())
            out_r.append(rlist[i])
            continue
        half_ang = 0.5 * ang
        tan_half = math.tan(half_ang)
        t_dist = min(float(fillet_radius) / max(tan_half, 1e-6), l_in * 0.48, l_out * 0.48)
        r_eff = t_dist * tan_half
        if r_eff < 1e-6:
            out_p.append(p_curr.copy())
            out_r.append(rlist[i])
            continue
        p_a = p_curr + u_in * t_dist
        p_b = p_curr + u_out * t_dist
        bis = (u_in + u_out).normalized()
        center = p_curr + bis * (r_eff / max(math.sin(half_ang), 1e-6))
        ea = (p_a - center).normalized()
        eb = (p_b - center).normalized()
        plane_n = ea.cross(eb)
        if plane_n.length < 1e-8:
            out_p.append(p_curr.copy())
            out_r.append(rlist[i])
            continue
        plane_n.normalize()
        eb_ortho = plane_n.cross(ea).normalized()
        sweep_ang = math.atan2(eb.dot(eb_ortho), max(-1.0, min(1.0, eb.dot(ea))))
        r_prev = rlist[(i - 1) % n]
        r_next = rlist[(i + 1) % n]
        r_a = rlist[i] + (r_prev - rlist[i]) * (t_dist / l_in)
        r_b = rlist[i] + (r_next - rlist[i]) * (t_dist / l_out)
        for k in range(segs + 1):
            frac = k / segs
            th = sweep_ang * frac
            pt = center + (ea * math.cos(th) + eb_ortho * math.sin(th)) * r_eff
            rad = r_a + (r_b - r_a) * frac
            if not out_p or (pt - out_p[-1]).length > 1e-6:
                out_p.append(pt)
                out_r.append(rad)
    if not closed:
        if (pvecs[-1] - out_p[-1]).length > 1e-6:
            out_p.append(pvecs[-1].copy())
            out_r.append(rlist[-1])
    elif len(out_p) > 2 and (out_p[-1] - out_p[0]).length <= 1e-6:
        out_p.pop()
        out_r.pop()
    return out_p, out_r


def compute_rmf_frames(pvecs, closed=False, up_hint=None):
    """Wang et al. (2008) Double-Reflection Rotation-Minimizing Frames with closed-loop twist closure.

    Returns list of `(point, tangent, normal, binormal, arc_len)` where `(normal, binormal, tangent)`
    forms a strictly right-handed orthonormal basis (`normal x binormal == tangent`).
    """
    n_pts = len(pvecs)
    if n_pts < 2:
        return []

    tangents = []
    for i in range(n_pts):
        if closed:
            t_prev = pvecs[i] - pvecs[(i - 1) % n_pts]
            t_next = pvecs[(i + 1) % n_pts] - pvecs[i]
            t = (t_prev.normalized() if t_prev.length > 1e-9 else Vector((0, 0, 0))) + (
                t_next.normalized() if t_next.length > 1e-9 else Vector((0, 0, 0))
            )
        elif i == 0:
            t = pvecs[1] - pvecs[0]
        elif i == n_pts - 1:
            t = pvecs[-1] - pvecs[-2]
        else:
            t_prev = pvecs[i] - pvecs[i - 1]
            t_next = pvecs[i + 1] - pvecs[i]
            t = (t_prev.normalized() if t_prev.length > 1e-9 else Vector((0, 0, 0))) + (
                t_next.normalized() if t_next.length > 1e-9 else Vector((0, 0, 0))
            )
        if t.length < 1e-9:
            t = tangents[-1] if tangents else Vector((0.0, 0.0, 1.0))
        else:
            t.normalize()
        tangents.append(t)

    # Arc lengths
    arc_lens = [0.0]
    for i in range(1, n_pts):
        arc_lens.append(arc_lens[-1] + (pvecs[i] - pvecs[i - 1]).length)
    total_len = arc_lens[-1] + ((pvecs[0] - pvecs[-1]).length if closed else 0.0)

    # Initial frame
    t0 = tangents[0]
    if up_hint is not None:
        uh = Vector(up_hint)
        nrm = uh - t0 * uh.dot(t0)
        if nrm.length < 1e-6:
            ref = Vector((1.0, 0.0, 0.0)) if abs(t0.z) > 0.9 else Vector((0.0, 0.0, 1.0))
            nrm = ref.cross(t0)
    else:
        ref = Vector((1.0, 0.0, 0.0)) if abs(t0.z) > 0.9 else Vector((0.0, 0.0, 1.0))
        nrm = ref.cross(t0)
    nrm.normalize()
    binrm = t0.cross(nrm).normalized()

    normals = [nrm]
    binormals = [binrm]

    def _step_double_reflection(xi, xj, ti, tj, ri):
        v1 = xj - xi
        c1 = v1.dot(v1)
        if c1 < 1e-12:
            r_next = ri - tj * ri.dot(tj)
            return r_next.normalized() if r_next.length > 1e-9 else ri.copy()
        r_l = ri - (2.0 / c1) * v1.dot(ri) * v1
        t_l = ti - (2.0 / c1) * v1.dot(ti) * v1
        v2 = tj - t_l
        c2 = v2.dot(v2)
        if c2 > 1e-12:
            r_next = r_l - (2.0 / c2) * v2.dot(r_l) * v2
        else:
            r_next = r_l
        r_next = r_next - tj * r_next.dot(tj)
        if r_next.length < 1e-9:
            alt = Vector((1.0, 0.0, 0.0)) if abs(tj.z) > 0.9 else Vector((0.0, 0.0, 1.0))
            r_next = alt.cross(tj)
        return r_next.normalized()

    for i in range(n_pts - 1):
        r_next = _step_double_reflection(pvecs[i], pvecs[i + 1], tangents[i], tangents[i + 1], normals[-1])
        s_next = tangents[i + 1].cross(r_next).normalized()
        normals.append(r_next)
        binormals.append(s_next)

    if closed and total_len > 1e-9:
        r_close = _step_double_reflection(pvecs[-1], pvecs[0], tangents[-1], tangents[0], normals[-1])
        phi = math.atan2(r_close.dot(binormals[0]), max(-1.0, min(1.0, r_close.dot(normals[0]))))
        if abs(phi) > 1e-7:
            for i in range(n_pts):
                ang = -phi * (arc_lens[i] / total_len)
                ca, sa = math.cos(ang), math.sin(ang)
                ri = normals[i] * ca + binormals[i] * sa
                normals[i] = ri.normalized()
                binormals[i] = tangents[i].cross(normals[i]).normalized()

    return [
        (pvecs[i], tangents[i], normals[i], binormals[i], arc_lens[i])
        for i in range(n_pts)
    ]


def add_spline_tube(bm, pts, radii, segs=None, mat_idx=0, closed=False, cap_ends=True, *,
                    substeps=1, fillet_radius=None, fillet_arc_segs=None, up_hint=None):
    """Sweep a circular profile along `pts` using Centripetal Catmull-Rom + Wang 2008 Double-Reflection RMF.

    Improvements over legacy Bishop sweep:
      - Centripetal Catmull-Rom (`alpha=0.5`, cusp/overshoot-free) when `substeps > 1`.
      - Optional constant-radius circular tangent-arc elbows via `fillet_radius` (ideal for mechanical
        pipes, handrails, and streetlight arms without flattening at bends).
      - Strictly outward face winding on BOTH side walls and end caps (works even when `cap_ends=False`).
      - Closed-loop twist closure when `closed=True`.
      - Distortion-free continuous cylindrical UVs (`UVMap`) with a single longitudinal seam (`e.seam=True`).
    """
    segs = max(4, int(segs)) if segs is not None else _active_tier().resolve_segs("tube")
    pvecs = [Vector(p) for p in pts]
    if len(pvecs) < 2:
        return []
    if isinstance(radii, (int, float)):
        rlist = [float(radii)] * len(pvecs)
    else:
        rlist = [float(r) for r in radii]
        if len(rlist) < len(pvecs):
            rlist = rlist + [rlist[-1]] * (len(pvecs) - len(rlist))
        elif len(rlist) > len(pvecs):
            rlist = rlist[:len(pvecs)]

    pvecs, rlist = _dedupe_polyline(pvecs, rlist, closed=closed)
    if len(pvecs) < 2:
        return []

    if fillet_radius is not None and float(fillet_radius) > 1e-6 and len(pvecs) >= 3:
        f_segs = int(fillet_arc_segs) if fillet_arc_segs is not None else max(6, int(substeps) * 3, int(segs) // 2)
        pvecs, rlist = _fillet_3d_polyline(pvecs, rlist, float(fillet_radius), arc_segs=f_segs, closed=closed)
    elif substeps > 1:
        pvecs, rlist = _catmull_rom_spline(pvecs, rlist, substeps, closed=closed, alpha=0.5)

    n_pts = len(pvecs)
    if n_pts < 2:
        return []

    frames = compute_rmf_frames(pvecs, closed=closed, up_hint=up_hint)
    rings = []
    for i, (pt, _tan, nrm, binrm, _s) in enumerate(frames):
        rad = rlist[i]
        ring = []
        for k in range(segs):
            ang = 2.0 * math.pi * k / segs
            offset = (nrm * math.cos(ang) + binrm * math.sin(ang)) * rad
            ring.append(bm.verts.new(pt + offset))
        rings.append(ring)

    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    arc_lens = [fr[4] for fr in frames]
    total_len = arc_lens[-1] + ((pvecs[0] - pvecs[-1]).length if closed else 0.0)
    r_mean = max(1e-4, sum(rlist) / len(rlist))
    circum = 2.0 * math.pi * r_mean
    denom = max(total_len, circum, 1e-4)
    u_span = 0.996 * (circum / denom)
    v_span = 0.996 * (total_len / denom)

    created = []
    limit = n_pts if closed else n_pts - 1
    for i in range(limit):
        inext = (i + 1) % n_pts
        s0 = arc_lens[i]
        s1 = total_len if (closed and i == n_pts - 1) else arc_lens[inext]
        v0 = 0.002 + v_span * (s0 / max(total_len, 1e-6))
        v1 = 0.002 + v_span * (s1 / max(total_len, 1e-6))
        for k in range(segs):
            kn = (k + 1) % segs
            u0 = 0.002 + u_span * (k / segs)
            u1 = 0.002 + u_span * ((k + 1) / segs)
            # Right-handed basis (nrm, binrm, tan): [r[i][k], r[i][kn], r[inext][kn], r[inext][k]] winds OUTWARD!
            f = bm.faces.new([rings[i][k], rings[i][kn], rings[inext][kn], rings[inext][k]])
            f.material_index = mat_idx
            uvs = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
            for lp, uv_val in zip(f.loops, uvs):
                lp[uv_layer].uv = uv_val
            created.append(f)
        # Mark single longitudinal UV seam along k=0 edge
        seam_e = bm.edges.get((rings[i][0], rings[inext][0]))
        if seam_e is not None:
            seam_e.seam = True

    cap_faces = []
    if not closed and cap_ends:
        if rlist[0] > 1e-6:
            if segs <= 4:
                f0 = bm.faces.new(list(reversed(rings[0])))
                f0.material_index = mat_idx
                cap_faces.append(f0)
            else:
                c0 = bm.verts.new(pvecs[0])
                for k in range(segs):
                    kn = (k + 1) % segs
                    f0 = bm.faces.new([c0, rings[0][kn], rings[0][k]])
                    f0.material_index = mat_idx
                    cap_faces.append(f0)
        if rlist[-1] > 1e-6:
            if segs <= 4:
                f1 = bm.faces.new(rings[-1])
                f1.material_index = mat_idx
                cap_faces.append(f1)
            else:
                c1 = bm.verts.new(pvecs[-1])
                for k in range(segs):
                    kn = (k + 1) % segs
                    f1 = bm.faces.new([c1, rings[-1][k], rings[-1][kn]])
                    f1.material_index = mat_idx
                    cap_faces.append(f1)
        for cf in cap_faces:
            for k_idx, lp in enumerate(cf.loops):
                ang = 2.0 * math.pi * k_idx / max(len(cf.loops), 1)
                lp[uv_layer].uv = (
                    0.5 + 0.12 * math.cos(ang),
                    0.5 + 0.12 * math.sin(ang),
                )
    return [v for rg in rings for v in rg]


def add_pipe_socket_collar(
    bm,
    origin,
    axis,
    r_pipe,
    *,
    r_collar=None,
    length=None,
    flange_r=None,
    flange_t=None,
    segs=None,
    bevel=0.003,
    mat_idx=0,
    closed_back=False,
):
    """Build a machined/cast stepped pipe socket collar or mast-clamping flange aligned along `axis`.

    - Positioned so the flange base sits at `origin` and the sleeve extends `+length` along `axis`.
    - When `closed_back=False` (default), generates an all-quad watertight hollow collar with inner bore
      `r_bore = r_pipe * 0.85` (zero coplanar overlap with the inserted pipe!).
    - When `closed_back=True`, closes the back face (`z=0`) as a solid blind mounting socket.
    """
    rp = max(0.004, float(r_pipe))
    rc = float(r_collar) if r_collar is not None else rp * 1.42
    rc = max(rp + 0.004, rc)
    ln = float(length) if length is not None else max(0.045, rp * 2.4)
    fr = float(flange_r) if flange_r is not None else rc * 1.32
    fr = max(rc + 0.004, fr)
    ft = float(flange_t) if flange_t is not None else max(0.012, min(ln * 0.30, 0.028))
    b = min(max(0.001, float(bevel)), ft * 0.32, (rc - rp) * 0.45, (fr - rc) * 0.45, ln * 0.15)
    r_bore = max(0.002, rp * 0.85)

    n_segs = max(6, int(segs)) if segs is not None else _active_tier().resolve_segs("hero")
    if closed_back:
        prof = [
            (0.0, 0.0),
            (fr * 0.5, 0.0),
            (fr - b, 0.0),
            (fr, b),
            (fr, ft - b),
            (fr - b, ft),
            (rc + b, ft),
            (rc, ft + b),
            (rc, ln - b),
            (rc - b, ln),
            (r_bore + b, ln),
            (r_bore, ln - b),
            (r_bore, ft),
            (0.0, ft),
        ]
        verts = add_revolved_profile(
            bm,
            prof,
            segs=n_segs,
            center=origin,
            axis=axis,
            mat_idx=mat_idx,
            cap_poles=False,
        )
        ensure_all_islands_outward(bm)
        return verts

    # Closed toroidal hollow sleeve (100% welded all-quad manifold, 0 boundary edges, 0 duplicate verts)
    prof = [
        (r_bore, 0.0),
        (fr - b, 0.0),
        (fr, b),
        (fr, ft - b),
        (fr - b, ft),
        (rc + b, ft),
        (rc, ft + b),
        (rc, ln - b),
        (rc - b, ln),
        (r_bore + b, ln),
        (r_bore, ln - b),
    ]
    zdir = Vector(axis).normalized()
    ref = Vector((1.0, 0.0, 0.0)) if abs(zdir.z) > 0.92 else Vector((0.0, 0.0, 1.0))
    xdir = ref.cross(zdir).normalized()
    ydir = zdir.cross(xdir).normalized()
    c = Vector(origin)
    n_p = len(prof)
    vr = []
    for k in range(n_segs):
        ang = 2.0 * math.pi * k / n_segs
        radial = xdir * math.cos(ang) + ydir * math.sin(ang)
        vr.append([bm.verts.new(c + radial * r + zdir * z) for r, z in prof])
    created = []
    for k in range(n_segs):
        kn = (k + 1) % n_segs
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = bm.faces.new((vr[k][p], vr[kn][p], vr[kn][pn], vr[k][pn]))
            f.material_index = mat_idx
            created.append(f)
    if _island_signed_volume(bm.verts, created) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created)
    for f in created:
        f.normal_update()
    _apply_uv_rect_to_faces(bm, created)
    return [v for rg in vr for v in rg]


def add_revolved_profile(bm, profile_rz, segs=None, center=(0, 0, 0), axis=(0, 0, 1),
                         mat_idx=0, cap_poles=True):
    """Lathe a list of `(r, z)` points around `axis` with clean quad edge rings."""
    segs = max(3, int(segs)) if segs is not None else _active_tier().resolve_segs("hero")
    zdir = Vector(axis).normalized()
    ref = Vector((1, 0, 0)) if abs(zdir.z) > 0.92 else Vector((0, 0, 1))
    xdir = ref.cross(zdir).normalized()
    ydir = zdir.cross(xdir).normalized()
    c = Vector(center)

    rings = []
    for r, z in profile_rz:
        if r < 1e-6:
            rings.append([bm.verts.new(c + zdir * z)])
        else:
            rg = []
            for k in range(segs):
                ang = 2.0 * math.pi * k / segs
                rg.append(bm.verts.new(c + (xdir * math.cos(ang) + ydir * math.sin(ang)) * r + zdir * z))
            rings.append(rg)

    created = []
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        if len(r0) == 1 and len(r1) == segs:
            pole = r0[0]
            for k in range(segs):
                kn = (k + 1) % segs
                f = bm.faces.new([pole, r1[k], r1[kn]])
                f.material_index = mat_idx
                created.append(f)
        elif len(r0) == segs and len(r1) == 1:
            pole = r1[0]
            for k in range(segs):
                kn = (k + 1) % segs
                f = bm.faces.new([r0[k], pole, r0[kn]])
                f.material_index = mat_idx
                created.append(f)
        elif len(r0) == segs and len(r1) == segs:
            for k in range(segs):
                kn = (k + 1) % segs
                f = bm.faces.new([r0[k], r0[kn], r1[kn], r1[k]])
                f.material_index = mat_idx
                created.append(f)

    if cap_poles and len(rings[0]) == segs and profile_rz[0][0] > 1e-6:
        fb = bm.faces.new(list(reversed(rings[0])))
        fb.material_index = mat_idx
        created.append(fb)
    if cap_poles and len(rings[-1]) == segs and profile_rz[-1][0] > 1e-6:
        ft = bm.faces.new(rings[-1])
        ft.material_index = mat_idx
        created.append(ft)
    _apply_uv_rect_to_faces(bm, created)
    return [v for rg in rings for v in rg]


def add_revolved_ring(
    bm,
    center,
    r_inner,
    r_outer,
    height,
    segs=None,
    bevel=0.0,
    mat_idx=0,
    cap_rings=3,
    bevel_segments=None,
):
    """Build a revolved disc (with concentric quad cap loops when `r_inner == 0`) or hollow collar.

    Corner bevels honor `bevel_segments` (defaulting to the active Detail Tier's `bevel_segs`: `1/2/3/4`)
    via smooth quarter-circle arc points rather than a hardcoded 1-segment chamfer.
    """
    tier = _active_tier()
    segs = max(3, int(segs)) if segs is not None else tier.resolve_segs("hero")
    b_segs = max(1, int(bevel_segments)) if bevel_segments is not None else tier.resolve_segs("bevel")
    hz = 0.5 * height
    b = min(bevel, max(0.0, 0.25 * height), max(0.0, 0.25 * (r_outer - r_inner)))

    def _arc_pts(rc_x, rc_z, a0, a1, n_seg, skip_first=False, skip_last=False):
        k_start = 1 if skip_first else 0
        k_end = (n_seg - 1) if skip_last else n_seg
        return [
            (
                rc_x + b * math.cos(a0 + (a1 - a0) * (k / n_seg)),
                rc_z + b * math.sin(a0 + (a1 - a0) * (k / n_seg)),
            )
            for k in range(k_start, k_end + 1)
        ]

    if r_inner <= 1e-5:
        r_cap = (r_outer - b) if b > 1e-5 else r_outer
        n_rings = max(1, int(cap_rings))
        fracs = [0.28, 0.58, 0.84] if n_rings == 3 else [(k + 1) / (n_rings + 1) for k in range(n_rings)]
        bot_pts = [(0.0, -hz)] + [(r_cap * f, -hz) for f in fracs] + [(r_cap, -hz)]
        top_pts = [(r_cap, hz)] + [(r_cap * f, hz) for f in reversed(fracs)] + [(0.0, hz)]
        if b > 1e-5:
            mid_pts = (
                _arc_pts(r_outer - b, -hz + b, 1.5 * math.pi, 2.0 * math.pi, b_segs, skip_first=True)
                + _arc_pts(r_outer - b, hz - b, 0.0, 0.5 * math.pi, b_segs, skip_last=True)
            )
        else:
            mid_pts = []
        prof = bot_pts + mid_pts + top_pts
        return add_revolved_profile(bm, prof, segs=segs, center=center, mat_idx=mat_idx, cap_poles=False)
    if b > 1e-5:
        prof = (
            _arc_pts(r_inner + b, -hz + b, math.pi, 1.5 * math.pi, b_segs)
            + _arc_pts(r_outer - b, -hz + b, 1.5 * math.pi, 2.0 * math.pi, b_segs)
            + _arc_pts(r_outer - b, hz - b, 0.0, 0.5 * math.pi, b_segs)
            + _arc_pts(r_inner + b, hz - b, 0.5 * math.pi, math.pi, b_segs)
        )
    else:
        prof = [
            (r_inner, -hz),
            (r_outer, -hz),
            (r_outer, hz),
            (r_inner, hz),
        ]
    c = Vector(center)
    n_p = len(prof)
    vr = []
    for k in range(segs):
        ang = 2.0 * math.pi * k / segs
        ca, sa = math.cos(ang), math.sin(ang)
        vr.append([bm.verts.new(c + Vector((r * ca, r * sa, z))) for r, z in prof])
    created = []
    for k in range(segs):
        kn = (k + 1) % segs
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = bm.faces.new((vr[k][p], vr[kn][p], vr[kn][pn], vr[k][pn]))
            f.material_index = mat_idx
            created.append(f)
    if _island_signed_volume(bm.verts, created) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created)
    for f in created:
        f.normal_update()
    _apply_uv_rect_to_faces(bm, created)
    return [v for rg in vr for v in rg]


def add_quad_sphere(bm, center, radius=0.5, segs=None, rings=None, scale=(1, 1, 1), mat_idx=0):
    """Build a UV/quad-ring sphere (never icosphere) centered at `center`."""
    tier = _active_tier()
    segs = max(6, int(segs)) if segs is not None else tier.resolve_segs("hero")
    rings = max(4, int(rings)) if rings is not None else tier.resolve_segs("rings")
    if isinstance(radius, (int, float)):
        rx = ry = rz = float(radius)
    else:
        rx, ry, rz = float(radius[0]), float(radius[1]), float(radius[2])
    rx *= scale[0]
    ry *= scale[1]
    rz *= scale[2]
    prof = [(0.0, -rz)]
    for i in range(1, rings):
        phi = -0.5 * math.pi + math.pi * i / rings
        r = math.cos(phi)
        z = math.sin(phi) * rz
        prof.append((r, z))
    prof.append((0.0, rz))

    c = Vector(center)
    v_rings = []
    for r, z in prof:
        if r < 1e-6:
            v_rings.append([bm.verts.new(c + Vector((0, 0, z)))])
        else:
            rg = []
            for k in range(segs):
                ang = 2.0 * math.pi * k / segs
                rg.append(bm.verts.new(c + Vector((r * math.cos(ang) * rx, r * math.sin(ang) * ry, z))))
            v_rings.append(rg)
    created = []
    for i in range(len(v_rings) - 1):
        r0, r1 = v_rings[i], v_rings[i + 1]
        if len(r0) == 1:
            for k in range(segs):
                created.append(bm.faces.new([r0[0], r1[(k + 1) % segs], r1[k]]))
        elif len(r1) == 1:
            for k in range(segs):
                created.append(bm.faces.new([r0[k], r0[(k + 1) % segs], r1[0]]))
        else:
            for k in range(segs):
                kn = (k + 1) % segs
                created.append(bm.faces.new([r0[k], r0[kn], r1[kn], r1[k]]))
    for f in created:
        f.material_index = mat_idx
    _apply_uv_rect_to_faces(bm, created)
    return [v for rg in v_rings for v in rg]


def add_mitered_frame(
    bm,
    center,
    width,
    height,
    bar_w=0.055,
    bar_d=0.038,
    facing_axis="+Y",
    mat_idx=0,
    *,
    front_inset=0.0,
    step_depth=0.0,
):
    """Build a single-manifold 45-deg mitered picture/mirror frame centered on `center`.

    Pass `front_inset > 0` and `step_depth > 0` (e.g. `front_inset=0.007, step_depth=0.009`)
    for a stepped beveled museum molding profile; default `0.0` preserves a clean flat frame.
    """
    hw, hh = 0.5 * width, 0.5 * height
    iw, ih = max(0.02, hw - bar_w), max(0.02, hh - bar_w)
    hd = 0.5 * bar_d

    rot = _facing_basis(facing_axis)
    c = Vector(center)

    bf = min(max(0.0, float(front_inset)), bar_w * 0.35)
    sd = min(max(0.0, float(step_depth)), bar_d * 0.45)

    created = []
    if bf > 1e-6 or sd > 1e-6:
        signs = [(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)]
        prof_specs = [
            (hw, hh, -hd),
            (hw, hh, hd - sd),
            (hw - bf, hh - bf, hd),
            (iw + bf, ih + bf, hd),
            (iw, ih, hd - sd),
            (iw, ih, -hd),
        ]
        rings = [
            [bm.verts.new((rot @ Vector((sx * hx, sy * hy, pz))) + c) for sx, sy in signs]
            for hx, hy, pz in prof_specs
        ]
        n_p = len(rings)
        for p in range(n_p):
            pn = (p + 1) % n_p
            for k in range(4):
                kn = (k + 1) % 4
                created.append(bm.faces.new([rings[p][k], rings[p][kn], rings[pn][kn], rings[pn][k]]))
        out_verts = [v for rg in rings for v in rg]
    else:
        outer_f = [(-hw, -hh, hd), (hw, -hh, hd), (hw, hh, hd), (-hw, hh, hd)]
        outer_b = [(-hw, -hh, -hd), (hw, -hh, -hd), (hw, hh, -hd), (-hw, hh, -hd)]
        inner_f = [(-iw, -ih, hd), (iw, -ih, hd), (iw, ih, hd), (-iw, ih, hd)]
        inner_b = [(-iw, -ih, -hd), (iw, -ih, -hd), (iw, ih, -hd), (-iw, ih, -hd)]

        def _mk(pts):
            return [bm.verts.new((rot @ Vector(p)) + c) for p in pts]

        vo_f, vo_b, vi_f, vi_b = _mk(outer_f), _mk(outer_b), _mk(inner_f), _mk(inner_b)
        for k in range(4):
            kn = (k + 1) % 4
            created.append(bm.faces.new([vo_f[k], vo_f[kn], vi_f[kn], vi_f[k]]))
            created.append(bm.faces.new([vi_b[k], vi_b[kn], vo_b[kn], vo_b[k]]))
            created.append(bm.faces.new([vo_b[k], vo_b[kn], vo_f[kn], vo_f[k]]))
            created.append(bm.faces.new([vi_f[k], vi_f[kn], vi_b[kn], vi_b[k]]))
        out_verts = vo_f + vo_b + vi_f + vi_b

    if _island_signed_volume(bm.verts, created) < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=created)
    for f in created:
        f.material_index = mat_idx
        f.normal_update()
    _apply_uv_rect_to_faces(bm, created)
    return out_verts


def add_uv_mapped_sign_plate(bm, center, width, height, thickness=0.015, facing_axis="+Y",
                             mat_front=0, mat_back=0, uv_rect=(0.0, 0.0, 1.0, 1.0),
                             graphic_uv_name="GraphicUV"):
    """Build a crisp Dual-UV plate with `(u0,v0,u1,v1)` mapped cleanly onto `GraphicUV`."""
    hw, hh, hd = 0.5 * width, 0.5 * height, 0.5 * thickness
    rot = _facing_basis(facing_axis)
    c = Vector(center)
    f_pts = [(-hw, -hh, hd), (hw, -hh, hd), (hw, hh, hd), (-hw, hh, hd)]
    b_pts = [(-hw, -hh, -hd), (hw, -hh, -hd), (hw, hh, -hd), (-hw, hh, -hd)]
    vf = [bm.verts.new((rot @ Vector(p)) + c) for p in f_pts]
    vb = [bm.verts.new((rot @ Vector(p)) + c) for p in b_pts]

    front = bm.faces.new(vf)
    front.material_index = mat_front
    back = bm.faces.new(list(reversed(vb)))
    back.material_index = mat_back
    sides = []
    for k in range(4):
        kn = (k + 1) % 4
        sf = bm.faces.new([vb[k], vb[kn], vf[kn], vf[k]])
        sf.material_index = mat_back
        sides.append(sf)

    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    guv_layer = bm.loops.layers.uv.get(graphic_uv_name) or bm.loops.layers.uv.new(graphic_uv_name)
    u0, v0, u1, v1 = uv_rect
    corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    for lp, (u, v) in zip(front.loops, corners):
        lp[uv_layer].uv = (u, v)
        lp[guv_layer].uv = (u, v)
    _apply_uv_rect_to_faces(bm, [back] + sides, "UVMap")
    return vf + vb


def add_curved_leaf(bm, origin, direction, up_hint=(0, 0, 1), length=0.45, width=0.08,
                    droop=0.14, segs=6, mat_idx=0, thickness=0.0025):
    """Build a curved, slightly folded 3D botanical leaflet/frond blade with `>= 1.6 mm` thickness."""
    o = Vector(origin)
    fwd = Vector(direction).normalized()
    uh = Vector(up_hint).normalized()
    side = fwd.cross(uh)
    if side.length < 1e-6:
        side = fwd.cross(Vector((1, 0, 0)))
    side.normalize()
    up = side.cross(fwd).normalized()

    half_t = max(0.0009, 0.5 * thickness)
    top_rows, bot_rows = [], []
    for i in range(segs + 1):
        t = i / segs
        w = width * math.sin(math.pi * max(0.03, min(0.97, t * 0.92 + 0.04)))
        bend = droop * (t ** 1.8)
        spine = o + fwd * (length * t) - up * bend
        pts_c = [spine - side * w + up * (w * 0.14), spine, spine + side * w + up * (w * 0.14)]
        top_rows.append([bm.verts.new(p + up * half_t) for p in pts_c])
        bot_rows.append([bm.verts.new(p - up * half_t) for p in pts_c])

    created = []
    for i in range(segs):
        for c in range(2):
            created.append(bm.faces.new([top_rows[i][c], top_rows[i][c + 1], top_rows[i + 1][c + 1], top_rows[i + 1][c]]))
            created.append(bm.faces.new([bot_rows[i][c + 1], bot_rows[i][c], bot_rows[i + 1][c], bot_rows[i + 1][c + 1]]))
        created.append(bm.faces.new([top_rows[i][0], top_rows[i + 1][0], bot_rows[i + 1][0], bot_rows[i][0]]))
        created.append(bm.faces.new([bot_rows[i][2], bot_rows[i + 1][2], top_rows[i + 1][2], top_rows[i][2]]))
    for c in range(2):
        created.append(bm.faces.new([top_rows[0][c + 1], top_rows[0][c], bot_rows[0][c], bot_rows[0][c + 1]]))
        created.append(bm.faces.new([top_rows[-1][c], top_rows[-1][c + 1], bot_rows[-1][c + 1], bot_rows[-1][c]]))
    for f in created:
        f.material_index = mat_idx
    _apply_uv_rect_to_faces(bm, created)
    return [v for row in (top_rows + bot_rows) for v in row]


def add_bougainvillea_cluster(bm, center, radius=0.055, bract_mat_idx=0, stamen_mat_idx=0,
                              rot_euler=(0, 0, 0)):
    """Build a 3-bract papery bougainvillea cluster with tiny central stamen."""
    m = Euler(rot_euler, "XYZ").to_matrix()
    c = Vector(center)
    for k in range(3):
        ang = 2.0 * math.pi * k / 3.0
        local_dir = Vector((math.cos(ang), math.sin(ang), 0.35)).normalized()
        world_dir = (m @ local_dir).normalized()
        world_up = (m @ Vector((0, 0, 1))).normalized()
        stem_off = (m @ Vector((math.cos(ang) * radius * 0.22, math.sin(ang) * radius * 0.22, k * 0.003)))
        add_curved_leaf(
            bm, c + stem_off, world_dir, up_hint=world_up, length=radius * 1.05,
            width=radius * 0.62, droop=radius * 0.12, segs=3, mat_idx=bract_mat_idx, thickness=0.002,
        )
    add_quad_sphere(bm, c + (m @ Vector((0, 0, radius * 0.28))), radius=radius * 0.14,
                    segs=8, rings=4, mat_idx=stamen_mat_idx)


def add_breeze_block(bm, center, size=0.295, depth=0.10, facing_axis="+Y", mat_idx=0,
                     *, height=None, style="diamond", n_ring=24):
    """Build a manifold Art-Deco pierced concrete breeze block (`style='quatrefoil'` or `'diamond'`)."""
    axis_map = {
        "+Y": Matrix.Rotation(-0.5 * math.pi, 3, "X"),
        "-Y": Matrix.Rotation(0.5 * math.pi, 3, "X"),
        "+X": Matrix.Rotation(0.5 * math.pi, 3, "Y"),
        "-X": Matrix.Rotation(-0.5 * math.pi, 3, "Y"),
        "+Z": Matrix.Identity(3),
    }
    rot = axis_map.get(facing_axis, Matrix.Rotation(-0.5 * math.pi, 3, "X"))
    c = Vector(center)
    blk_w = float(size)
    blk_h = float(size if height is None else height)

    if str(style).lower() == "quatrefoil":
        hw = 0.5 * blk_w
        hh = 0.5 * blk_h
        hd = 0.5 * depth
        n_r = max(12, int(n_ring))
        outer_uv, inner_uv, inner_bev_uv = [], [], []
        for k in range(n_r):
            ang = (k / n_r) * math.tau
            ca, sa = math.cos(ang), math.sin(ang)
            s_box = min(hw / max(abs(ca), 1e-6), hh / max(abs(sa), 1e-6))
            outer_uv.append((ca * s_box, sa * s_box))
            lobe = abs(math.cos(2.0 * ang)) ** 1.45
            r_fac = 0.43 + 0.37 * lobe
            inner_uv.append((ca * hw * r_fac, sa * hh * r_fac))
            inner_bev_uv.append((ca * hw * min(0.92, r_fac + 0.055), sa * hh * min(0.92, r_fac + 0.055)))

        def _pt(u, v, w):
            return (rot @ Vector((u, v, w))) + c

        bev_d = min(0.012, depth * 0.14)
        vo_f = [bm.verts.new(_pt(u, v, +hd)) for u, v in outer_uv]
        vo_b = [bm.verts.new(_pt(u, v, -hd)) for u, v in outer_uv]
        vb_f = [bm.verts.new(_pt(u, v, +hd)) for u, v in inner_bev_uv]
        vb_b = [bm.verts.new(_pt(u, v, -hd)) for u, v in inner_bev_uv]
        vi_f = [bm.verts.new(_pt(u, v, +hd - bev_d)) for u, v in inner_uv]
        vi_b = [bm.verts.new(_pt(u, v, -hd + bev_d)) for u, v in inner_uv]

        faces = []
        for k in range(n_r):
            kn = (k + 1) % n_r
            faces.append(bm.faces.new((vo_f[k], vo_f[kn], vb_f[kn], vb_f[k])))
            faces.append(bm.faces.new((vb_f[k], vb_f[kn], vi_f[kn], vi_f[k])))
            faces.append(bm.faces.new((vo_b[kn], vo_b[k], vb_b[k], vb_b[kn])))
            faces.append(bm.faces.new((vb_b[kn], vb_b[k], vi_b[k], vi_b[kn])))
            faces.append(bm.faces.new((vo_b[k], vo_b[kn], vo_f[kn], vo_f[k])))
            faces.append(bm.faces.new((vi_f[k], vi_f[kn], vi_b[kn], vi_b[k])))
        for f in faces:
            f.material_index = mat_idx
        _apply_uv_rect_to_faces(bm, faces)
        return vo_f + vo_b + vb_f + vb_b + vi_f + vi_b

    hs = 0.5 * blk_w
    wall = max(0.022, blk_w * 0.13)
    in_r = hs - wall

    def _local_box(lx, ly, sx, sy, sz):
        bverts = bmesh.ops.create_cube(bm, size=1.0)["verts"]
        for v in bverts:
            p = Vector((v.co.x * sx + lx, v.co.y * sy + ly, v.co.z * sz))
            v.co = (rot @ p) + c
        for v in bverts:
            for f in v.link_faces:
                f.material_index = mat_idx

    _local_box(0.0, hs - 0.5 * wall, blk_w, wall, depth)
    _local_box(0.0, -hs + 0.5 * wall, blk_w, wall, depth)
    _local_box(-hs + 0.5 * wall, 0.0, wall, blk_w - 2.0 * wall, depth)
    _local_box(hs - 0.5 * wall, 0.0, wall, blk_w - 2.0 * wall, depth)
    diag = in_r * 1.414
    for angle in (0.25 * math.pi, -0.25 * math.pi):
        m_d = rot @ Matrix.Rotation(angle, 3, "Z")
        bverts = bmesh.ops.create_cube(bm, size=1.0)["verts"]
        for v in bverts:
            p = Vector((v.co.x * (diag * 1.32), v.co.y * (wall * 0.72), v.co.z * (depth * 0.85)))
            v.co = (m_d @ p) + c
        for v in bverts:
            for f in v.link_faces:
                f.material_index = mat_idx


def deconflict_botanical_islands(bm, min_gap=0.008, iterations=4, max_step=0.015):
    """Separate overlapping leaf/petal islands via bounded non-oscillating impulse shifts."""
    bm.faces.ensure_lookup_table()
    if not bm.faces:
        return 0
    visited = set()
    islands = []
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        visited.add(f.index)
        iverts = set()
        while stack:
            cur = stack.pop()
            for v in cur.verts:
                iverts.add(v)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        if iverts:
            islands.append(list(iverts))

    n = len(islands)
    if n < 2:
        return 0

    def _stats(vs):
        mn = Vector((min(v.co.x for v in vs), min(v.co.y for v in vs), min(v.co.z for v in vs)))
        mx = Vector((max(v.co.x for v in vs), max(v.co.y for v in vs), max(v.co.z for v in vs)))
        ctr = 0.5 * (mn + mx)
        rad = 0.5 * (mx - mn).length
        return ctr, rad

    resolved = 0
    for _ in range(iterations):
        boxes = [_stats(vs) for vs in islands]
        shifts = [Vector((0.0, 0.0, 0.0)) for _ in range(n)]
        moved = False
        for i in range(n):
            ci, ri = boxes[i]
            for j in range(i + 1, n):
                cj, rj = boxes[j]
                delta = ci - cj
                dist = delta.length
                need = 0.45 * (ri + rj) + min_gap
                if dist < need:
                    direction = delta.normalized() if dist > 1e-6 else Vector((0.0, 0.0, 1.0))
                    push = min(max_step, 0.35 * (need - dist))
                    shifts[i] += direction * push
                    shifts[j] -= direction * push
                    moved = True
                    resolved += 1
        if not moved:
            break
        for vs, sh in zip(islands, shifts):
            if sh.length > 1e-6:
                if sh.length > max_step:
                    sh = sh.normalized() * max_step
                for v in vs:
                    v.co += sh
    bm.normal_update()
    return resolved
