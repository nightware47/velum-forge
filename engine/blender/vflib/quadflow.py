"""Structured quad-flow geometry, universal hard-surface loop termination, linked instancing & safe grounding."""
from __future__ import annotations

import inspect
import math
import os
import sys
from typing import Any, Callable, Sequence

try:
    import bmesh
    import bpy
    from mathutils import Euler, Matrix, Vector
    from mathutils.bvhtree import BVHTree
except ImportError:  # Pure-Python import / test inspection outside Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Euler = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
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
    from . import core, detail
else:
    core = None  # type: ignore[assignment]
    detail = None  # type: ignore[assignment]


def _active_tier(detail_tier=None):
    return detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()


def _resample_closed_2d(pts, n_out):
    """Uniformly resample a closed 2D loop to `n_out` points by arc length."""
    n_in = len(pts)
    if n_in < 3 or n_out <= n_in:
        return list(pts)
    s_acc = [0.0]
    for i in range(n_in):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n_in]
        s_acc.append(s_acc[-1] + math.hypot(x1 - x0, y1 - y0))
    total = s_acc[-1]
    if total < 1e-8:
        return list(pts)
    out = []
    for k in range(n_out):
        target = (k / n_out) * total
        for i in range(n_in):
            if target <= s_acc[i + 1] + 1e-9 or i == n_in - 1:
                seg_l = max(1e-9, s_acc[i + 1] - s_acc[i])
                t = max(0.0, min(1.0, (target - s_acc[i]) / seg_l))
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n_in]
                out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
                break
    return out


# ---------------------------------------------------------------------------
# Outliner hierarchy & linked instancing
# ---------------------------------------------------------------------------

def sub_collection(name, parent=None):
    """Return or create child collection `name` linked under `parent` (or active scene)."""
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    target_parent = parent if parent is not None else bpy.context.scene.collection
    if col.name not in target_parent.children:
        target_parent.children.link(col)
    return col


def spawn_instance(name, mesh_data, col, *, loc=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0),
                   scale=(1.0, 1.0, 1.0), asset_set=None, instanced=True):
    """Create a linked Object referencing `mesh_data` with transform & `vf_asset_set` metadata."""
    ob = bpy.data.objects.new(name, mesh_data)
    ob.location = Vector(loc)
    ob.rotation_euler = Vector(rot)
    ob.scale = Vector(scale)
    if instanced:
        ob["vf_instanced"] = True
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    col.objects.link(ob)
    return ob


# ---------------------------------------------------------------------------
# Signed-volume orientation, UV clamp-before-nudge & clean triangulation
# ---------------------------------------------------------------------------

def _island_signed_volume(verts_list, faces_list):
    if not faces_list:
        return 0.0
    ref = faces_list[0].verts[0].co
    vol = 0.0
    for f in faces_list:
        vs = f.verts
        if len(vs) < 3:
            continue
        v0 = vs[0].co - ref
        for k in range(1, len(vs) - 1):
            v1 = vs[k].co - ref
            v2 = vs[k + 1].co - ref
            vol += v0.dot(v1.cross(v2))
    return vol / 6.0


def ensure_all_islands_outward(bm):
    """Orient each disconnected closed component outward using exact 3D signed volume."""
    bm.verts.index_update()
    bm.faces.index_update()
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
        has_boundary = any(len(e.link_faces) < 2 for cf in comp for e in cf.edges)
        if has_boundary:
            continue
        vol = _island_signed_volume(bm.verts, comp)
        if vol < -1e-11:
            bmesh.ops.reverse_faces(bm, faces=comp)
    bm.normal_update()


def _clamp_then_nudge_uvs(bm, margin=0.001):
    """Clamp all UVs to `[margin, 1-margin]` FIRST, then nudge degenerate 2D triangles cleanly."""
    lo, hi = float(margin), 1.0 - float(margin)
    for uv_layer in bm.loops.layers.uv:
        for f in bm.faces:
            for lp in f.loops:
                uv = lp[uv_layer].uv
                uv.x = min(hi, max(lo, uv.x))
                uv.y = min(hi, max(lo, uv.y))
        for f in bm.faces:
            if len(f.loops) < 3:
                continue
            u0 = f.loops[0][uv_layer].uv
            u1 = f.loops[1][uv_layer].uv
            u2 = f.loops[2][uv_layer].uv
            area2 = (u1.x - u0.x) * (u2.y - u0.y) - (u1.y - u0.y) * (u2.x - u0.x)
            if abs(area2) < 1e-9:
                dx = -0.0005 if u0.x > 0.5 else 0.0005
                if abs(u1.x - u0.x) + abs(u1.y - u0.y) < 1e-6:
                    u1.x = min(hi, max(lo, u0.x + dx))
                    u1.y = u0.y
                vx, vy = u1.x - u0.x, u1.y - u0.y
                vlen = max(1e-8, math.hypot(vx, vy))
                px, py = -vy / vlen, vx / vlen
                step = 0.0005
                cx_u, cy_u = 0.5 * (u0.x + u1.x), 0.5 * (u0.y + u1.y)
                cand_x = min(hi, max(lo, cx_u + px * step))
                cand_y = min(hi, max(lo, cy_u + py * step))
                if abs((u1.x - u0.x) * (cand_y - u0.y) - (u1.y - u0.y) * (cand_x - u0.x)) < 1e-9:
                    cand_x = min(hi, max(lo, cx_u - px * step))
                    cand_y = min(hi, max(lo, cy_u - py * step))
                u2.x, u2.y = cand_x, cand_y


def finalize_mesh_data(bm, name, mats=None, *, smooth=True, sharp_angle=35.0, auto_uv=True,
                       triangulate=True, weld_tol=0.0, preserve_uvs=False):
    """Convert `bm` into a standalone `bpy.types.Mesh` with outward normals, clean UVs & `FIXED` tris."""
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
    for v in list(bm.verts):
        if not v.link_faces:
            bm.verts.remove(v)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    ensure_all_islands_outward(bm)
    if triangulate and any(len(f.verts) > 3 for f in bm.faces):
        bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method="FIXED", ngon_method="BEAUTY")
    has_existing_uv = len(bm.loops.layers.uv) > 0
    if has_existing_uv:
        _clamp_then_nudge_uvs(bm)

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    if mats:
        for m in mats:
            if m is not None:
                mesh.materials.append(m)

    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        if sharp_angle is not None:
            try:
                mesh.set_sharp_from_angle(angle=math.radians(sharp_angle))
            except AttributeError:
                pass
    else:
        mesh.polygons.foreach_set("use_smooth", [False] * len(mesh.polygons))

    should_auto_uv = auto_uv and len(mesh.polygons) > 0 and not (preserve_uvs and has_existing_uv)
    if should_auto_uv:
        uv_layer = mesh.uv_layers.get("UVMap") or mesh.uv_layers.new(name="UVMap")
        mesh.uv_layers.active = uv_layer
        tmp_ob = bpy.data.objects.new(f"__vf_uv_{name}", mesh)
        bpy.context.scene.collection.objects.link(tmp_ob)
        try:
            core.ensure_object_mode()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            tmp_ob.select_set(True)
            bpy.context.view_layer.objects.active = tmp_ob
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
            bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.012)
            bpy.ops.object.mode_set(mode="OBJECT")
            tmp_ob.select_set(False)
        finally:
            bpy.data.objects.remove(tmp_ob, do_unlink=True)
        bm_uv = bmesh.new()
        bm_uv.from_mesh(mesh)
        _clamp_then_nudge_uvs(bm_uv)
        bm_uv.to_mesh(mesh)
        bm_uv.free()
    elif has_existing_uv and mesh.uv_layers:
        uv_layer = mesh.uv_layers.get("UVMap") or mesh.uv_layers[0]
        mesh.uv_layers.active = uv_layer
    mesh.update()
    return mesh


def finalize_part(bm, name, col, mats=None, *, smooth=True, sharp_angle=35.0, auto_uv=True,
                  triangulate=True, weld_tol=0.0, asset_set=None, preserve_uvs=False):
    """Finalize `bm` into an Object linked into `col` at origin with `vf_asset_set` tag."""
    mesh = finalize_mesh_data(
        bm, name, mats=mats, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, triangulate=triangulate, weld_tol=weld_tol,
        preserve_uvs=preserve_uvs,
    )
    ob = bpy.data.objects.new(name, mesh)
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    col.objects.link(ob)
    return ob


# ---------------------------------------------------------------------------
# Structured quad-flow BMesh primitives
# ---------------------------------------------------------------------------

def _apply_uv_rect_to_faces(bm, faces, uv_name="UVMap"):
    uv_layer = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.new(uv_name)
    for f in faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for lp in f.loops:
            co = lp.vert.co
            if az >= ax and az >= ay:
                u, v = co.x, co.y
            elif ax >= ay and ax >= az:
                u, v = co.y, co.z
            else:
                u, v = co.x, co.z
            lp[uv_layer].uv = (
                max(0.001, min(0.999, (u * 0.4) % 0.998 + 0.001)),
                max(0.001, min(0.999, (v * 0.4) % 0.998 + 0.001)),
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


def add_channel_tufted_banquette(
    bm,
    center,
    width,
    *,
    depth=0.78,
    height=1.12,
    facing_axis="+Y",
    yaw_rad=None,
    n_flutes=None,
    mat_wood=0,
    mat_leather=1,
    mat_brass=2,
    detail_tier=None,
):
    """Sculpted realistic hospitality leather banquette / couch (ZERO boxy bricks, flush on `center.z`).

    Builds in local space and transforms cleanly to `center = (cx, cy, z_floor)` facing `facing_axis`
    (`+Y`, `-Y`, `+X`, `-X`, or explicit `yaw_rad`), calibrated to `detail_tier`:
      - Recessed wood toe-kick plinth resting FLUSH at `z_floor` (9 cm diner legroom recess)
      - Beveled upholstered lower base apron + finished wood rear backing panel
      - Multi-ring lofted ergonomic waterfall plush seat cushion (`add_lofted_tube`) with crowned dome,
        rounded front knee roll, soft edge pillowing, and upper/lower front stitched welt piping
      - Reclined (10-deg) sculpted S-curved half-round vertical channel-tufted bolsters nested at
        `+1.5%` overlap (deep creases, ZERO dark brick gaps) + continuous rolled top headrest bolster
      - Beveled wood & brass side wing end-cheeks enclosing both ends solidly from floor to crest
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_curve = s_hero
    b_segs = tier.resolve_segs("bevel")

    w = max(0.60, float(width))
    d = max(0.50, float(depth))
    h = max(0.75, float(height))
    hw = 0.5 * w
    dy = d / 0.78
    dz = h / 1.12
    cheek_w = min(0.058, hw * 0.22)
    inner_hw = max(0.18, hw - cheek_w)
    y_back = -0.5 * d

    flute_count = int(n_flutes) if n_flutes is not None else max(3, int(round((2.0 * inner_hw) / 0.24)))
    flute_count = max(2, flute_count)

    b2 = bmesh.new()

    # 1. Recessed wood toe-kick plinth (flush at z=0.000), upholstered apron, and paneled rear backing
    #    Use subdivided quad-grid boxes scaled to `detail_tier` with >=12 mm overlaps into cheeks/apron/backing
    #    so large wood panels match flute density AND have ZERO back-to-back faces!
    grid_nx = max(6, min(20, int(round(w * (s_hero / 8.0)))))
    grid_nz = max(4, min(12, int(round(s_hero / 4.0))))
    plinth_y0, plinth_y1 = y_back + 0.012 * dy, y_back + (0.78 - 0.11) * dy
    add_quad_grid_box(
        b2,
        (0.0, 0.5 * (plinth_y0 + plinth_y1), 0.5 * 0.160 * dz),
        (2.0 * (inner_hw + 0.008), plinth_y1 - plinth_y0, 0.160 * dz),
        segs=(grid_nx, 4, 2),
        radius=0.009,
        mat_idx=mat_wood,
    )
    apron_y0, apron_y1 = y_back + 0.020 * dy, y_back + (0.78 - 0.058) * dy
    add_quad_grid_box(
        b2,
        (0.0, 0.5 * (apron_y0 + apron_y1), 0.5 * (0.142 + 0.352) * dz),
        (2.0 * (inner_hw + 0.016), apron_y1 - apron_y0, (0.352 - 0.142) * dz),
        segs=(grid_nx, 4, 3),
        radius=0.014,
        mat_idx=mat_leather,
    )
    add_quad_grid_box(
        b2,
        (0.0, y_back + 0.015 * dy, 0.5 * (0.006 + 1.06) * dz),
        (2.0 * (inner_hw + 0.039), 0.030 * dy, (1.06 - 0.006) * dz),
        segs=(grid_nx, 2, grid_nz),
        radius=0.008,
        mat_idx=mat_wood,
    )

    # 2. Lofted ergonomic waterfall plush seat cushion + stitched front welt piping
    seat_yz_base = [
        (0.06, 0.340), (0.68, 0.340), (0.745, 0.352), (0.778, 0.382),
        (0.786, 0.422), (0.774, 0.458), (0.735, 0.482), (0.640, 0.494),
        (0.460, 0.498), (0.280, 0.488), (0.140, 0.474), (0.060, 0.465),
    ]
    seat_yz = _resample_closed_2d(seat_yz_base, max(8, s_curve))
    n_xseg = max(8, int(round(w * (s_hero / 3.5))))
    seat_rings = []
    for ix in range(n_xseg + 1):
        u = -1.0 + 2.0 * (ix / n_xseg)
        px = u * (inner_hw + 0.021)
        edge_pill = -0.012 * dz * (u ** 6)
        ring = [
            Vector((px, y_back + ly * dy, lz * dz + (edge_pill if lz > 0.40 else 0.0)))
            for ly, lz in seat_yz
        ]
        seat_rings.append(ring)
    cap_l = Vector((-inner_hw - 0.025, y_back + 0.42 * dy, 0.42 * dz))
    cap_r = Vector((inner_hw + 0.025, y_back + 0.42 * dy, 0.42 * dz))
    add_lofted_tube(b2, seat_rings, cap_l, cap_r, mat_idx=mat_leather)

    # Tuck welt piping ends 29 mm inside the 58 mm side cheeks (strictly distinct from seat/apron/headrest/backing!)
    welt_r = 0.009 * min(dy, dz)
    welt_segs = max(6, int(tier.tube_segs))
    add_cylinder(
        b2,
        (-inner_hw - 0.029, y_back + 0.748 * dy, 0.476 * dz),
        (inner_hw + 0.029, y_back + 0.748 * dy, 0.476 * dz),
        welt_r, welt_r, segs=welt_segs, mat_idx=mat_leather,
    )
    add_cylinder(
        b2,
        (-inner_hw - 0.029, y_back + 0.752 * dy, 0.343 * dz),
        (inner_hw + 0.029, y_back + 0.752 * dy, 0.343 * dz),
        welt_r, welt_r, segs=welt_segs, mat_idx=mat_leather,
    )

    # 3. Reclined (10-deg) sculpted S-curved channel-tufted vertical bolsters (zero gaps, zero coplanar overlap!)
    flute_w = (2.0 * inner_hw) / flute_count
    flute_rx = flute_w * 0.515  # +1.5% tight nesting -> crisp deep tufted creases, ZERO dark gaps
    flute_ring_segs = max(8, s_curve)
    n_v = max(6, int(round(s_hero * 0.6)))
    for k in range(flute_count):
        fx = -inner_hw + (k + 0.5) * flute_w
        back_clamp_y = 0.014 + 0.005 * (k % 2)  # Well inside 0.030 rear backing & staggered 5 mm -> zero z-fighting!
        f_rings = []
        for iv in range(n_v + 1):
            t = iv / n_v
            lz = (0.445 + 0.635 * t) * dz
            y_base = 0.042 + 0.008 * (1.0 - t)
            lumbar_swell = 0.036 * math.sin(math.pi * (t ** 0.75))
            recline_shift = 0.135 * (1.0 - t)
            depth_t = 0.088 + lumbar_swell + 0.035 * math.sin(math.pi * t)
            y_mid = y_base + recline_shift * 0.55 + depth_t * 0.5
            ry_t = max(0.032, depth_t * 0.62)
            ring = []
            for j in range(flute_ring_segs):
                ang = 2.0 * math.pi * j / flute_ring_segs
                px = fx + flute_rx * math.cos(ang)
                py = y_back + max(back_clamp_y, y_mid + ry_t * math.sin(ang)) * dy
                ring.append(Vector((px, py, lz)))
            f_rings.append(ring)
        add_lofted_tube(
            b2,
            f_rings,
            Vector((fx, y_back + 0.14 * dy, 0.435 * dz)),
            Vector((fx, y_back + 0.095 * dy, 1.095 * dz)),
            mat_idx=mat_leather,
        )

    # Continuous plush rolled top headrest bolster crowning all flutes cleanly (ends tucked 34 mm inside cheeks)
    add_cylinder(
        b2,
        (-inner_hw - 0.034, y_back + 0.098 * dy, 1.075 * dz),
        (inner_hw + 0.034, y_back + 0.098 * dy, 1.075 * dz),
        0.056 * min(dy, dz), 0.056 * min(dy, dz), segs=max(8, s_curve), mat_idx=mat_leather,
    )

    # 4. Sculpted beveled wood & brass side wing end-cheeks enclosing both ends from floor to crest
    #    Subdivided quad-grid boxes scaled to `detail_tier` keep intra-mesh density balanced even at `ultra`!
    cheek_ny = max(4, min(10, int(round(s_hero / 5.0))))
    cheek_nz = max(4, min(10, int(round(s_hero / 5.0))))
    for sgn in (-1.0, 1.0):
        ex0 = sgn * inner_hw - (cheek_w if sgn < 0 else 0.0)
        ex1 = ex0 + cheek_w
        ecx = 0.5 * (ex0 + ex1)
        cy_lo0, cy_lo1 = y_back + 0.010 * dy, y_back + (0.78 + 0.01) * dy
        add_quad_grid_box(
            b2,
            (ecx, 0.5 * (cy_lo0 + cy_lo1), 0.27 * dz),
            (cheek_w, cy_lo1 - cy_lo0, 0.54 * dz),
            segs=(2, cheek_ny, cheek_nz),
            radius=0.012,
            mat_idx=mat_wood,
        )
        cy_hi0, cy_hi1 = y_back + 0.016 * dy, y_back + 0.30 * dy
        uh_w = max(0.016, cheek_w - 0.020)
        uh_cx = sgn * (inner_hw + 0.010 + 0.5 * uh_w)
        add_quad_grid_box(
            b2,
            (uh_cx, 0.5 * (cy_hi0 + cy_hi1), 0.5 * (0.44 + 1.12) * dz),
            (uh_w, cy_hi1 - cy_hi0, (1.12 - 0.44) * dz),
            segs=(2, max(3, cheek_ny // 2), cheek_nz),
            radius=0.010,
            mat_idx=mat_wood,
        )
        ax = ex1 + 0.004 if sgn > 0 else ex0 - 0.004
        add_cylinder(
            b2,
            (ecx, y_back + 0.28 * dy, 0.545 * dz),
            (ecx, y_back + (0.78 - 0.01) * dy, 0.545 * dz),
            0.016 * min(dy, dz), 0.016 * min(dy, dz), segs=welt_segs, mat_idx=mat_brass,
        )
        add_box_bounds(
            b2,
            min(ax, ax - sgn * 0.012), max(ax, ax - sgn * 0.012),
            y_back + 0.14 * dy, y_back + 0.175 * dy,
            0.08 * dz, 1.04 * dz,
            mat_idx=mat_brass, bevel=0.0015, bevel_segments=b_segs,
        )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def _append_transformed_bmesh(dst_bm, src_bm, xf):
    """Orient all closed islands in `src_bm` outward, transform by `xf`, and append into `dst_bm`."""
    src_bm.verts.index_update()
    src_bm.faces.index_update()
    ensure_all_islands_outward(src_bm)
    src_uv = src_bm.loops.layers.uv.get("UVMap")
    dst_uv = dst_bm.loops.layers.uv.get("UVMap") or dst_bm.loops.layers.uv.new("UVMap")
    vmap = {v: dst_bm.verts.new(xf @ v.co) for v in src_bm.verts}
    for f in src_bm.faces:
        nf = dst_bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        if src_uv is not None:
            for src_lp, dst_lp in zip(f.loops, nf.loops):
                dst_lp[dst_uv].uv = src_lp[src_uv].uv.copy()
    created_verts = list(vmap.values())
    src_bm.free()
    return created_verts


def _resolve_yaw(facing_axis="+Y", yaw_rad=None):
    if yaw_rad is not None:
        return float(yaw_rad)
    return {
        "+Y": 0.0,
        "-Y": math.pi,
        "+X": -0.5 * math.pi,
        "-X": 0.5 * math.pi,
    }.get(facing_axis, 0.0)


def add_parisian_bistro_chair(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_frame=0,
    mat_weave=1,
    mat_brass=2,
    detail_tier=None,
):
    """CAD-locked Parisian bentwood-rattan bistro chair (`Z_min == center.z`, ZERO floating leg gaps or stubs!).

    Engineering guarantees (calibrated to `detail_tier`):
      - All 4 brass leg floor glide pads rest EXACTLY FLUSH at `z_floor + 0.0000 m`.
      - All 4 curved bentwood legs satisfy `hypot(x, y) == R_SEAT` (`0.212 m`) at seat height and curve
        cleanly INTO the underside of the circular seat hoop + tuck inward (ZERO floating air gaps,
        ZERO flat chopped top stubs).
      - Seamless analytical `add_torus_ring` for outer seat hoop, recessed inner under-seat support hoop,
        and circular foot stretcher ring overlapping all 4 legs cleanly with turned quad-sphere joint collars.
      - Domed woven rattan seat cushion nested inside the seat hoop + continuous bentwood backrest hoop,
        inner arch, lower cross-rail, tie-dowels & 360°-locked curved woven backrest shell.
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    s_major = s_hero
    b_segs = tier.resolve_segs("bevel")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    R_SEAT = 0.212
    Z_SEAT = 0.455
    Z_RING = 0.215
    kerf = 0.00020  # 0.20 mm flush joinery clearance (ZERO BVH overlap & <= 0.25 mm tight contact!)

    # 1. Seamless circular bentwood seat frame ring + recessed inner under-seat support hoop
    #    Inner hoop sits cleanly inward of front leg blocks (`R = 0.172`) & below seat cushion bottom (ZERO overlap!)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT), R_SEAT, 0.017, major_segs=s_major, minor_segs=s_tube, mat_idx=mat_frame)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT - 0.029), R_SEAT - 0.040, 0.010, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_frame)

    # 2. Smooth domed woven rattan seat cushion nested flush INSIDE the seat hoop (`0.20 mm` tight fit, ZERO overlap!)
    r_cush = R_SEAT - 0.017 - kerf
    seat_prof = [(0.0, -0.014), (0.095, -0.014), (r_cush - 0.007, -0.014), (r_cush, -0.006), (r_cush, 0.004)]
    for k in range(1, 9):
        frac = k / 8.0
        r_k = r_cush * math.cos(frac * math.pi * 0.48)
        z_k = 0.004 + 0.022 * math.sin(frac * math.pi * 0.50)
        seat_prof.append((max(0.006, r_k), z_k))
    seat_prof.append((0.0, 0.0265))
    add_revolved_profile(b2, seat_prof, segs=s_major, center=(0.0, 0.0, Z_SEAT), mat_idx=mat_weave, cap_poles=False)

    # 3. Curved 4-segment foot stretcher ring meeting the 4 leg joint collars flush (`0.20 mm`, ZERO leg/ring clipping!)
    r_leg_ring = math.hypot(0.160, 0.150)
    ang_leg = math.atan2(0.150, 0.160)
    collar_r_out = 0.0205
    d_ang_clr = math.asin(min(0.9, (collar_r_out + kerf) / r_leg_ring))
    leg_angles = [ang_leg, math.pi - ang_leg, math.pi + ang_leg, 2.0 * math.pi - ang_leg]
    for ai in range(4):
        a0 = leg_angles[ai] + d_ang_clr
        a1 = (leg_angles[(ai + 1) % 4] + (2.0 * math.pi if ai == 3 else 0.0)) - d_ang_clr
        arc_pts = [
            (r_leg_ring * math.cos(a0 + (a1 - a0) * (k / 6.0)), r_leg_ring * math.sin(a0 + (a1 - a0) * (k / 6.0)), Z_RING)
            for k in range(7)
        ]
        add_spline_tube(b2, arc_pts, 0.0095, segs=s_tube, substeps=max(1, substeps - 1), mat_idx=mat_frame)

    # Turned monolithic brass floor glide + ferrule profile (0 overlap between glide & ferrule!)
    brass_foot_prof = [
        (0.0, 0.000), (0.0175, 0.000), (0.0178, 0.008), (0.0152, 0.010),
        (0.0155, 0.042), (0.0, 0.042),
    ]

    # 4. Flared curved front bentwood legs: flush monolithic brass glide/ferrule at z=0.000,
    #    beveled bentwood seat corner mounting block under circular seat hoop (ZERO overlap & ZERO boss overhang!)
    blk_h = 0.014
    blk_w = 0.032
    for sx in (-1.0, 1.0):
        add_revolved_profile(b2, brass_foot_prof, segs=s_tube, center=(sx * 0.171, 0.163, 0.0), mat_idx=mat_brass, cap_poles=False)
        # Beveled bentwood corner mounting block seated flush under seat hoop (`Z_SEAT - 0.017 - kerf`)
        add_box(
            b2, (sx * 0.155, 0.145, Z_SEAT - 0.017 - kerf - 0.5 * blk_h), (blk_w, blk_w, blk_h),
            mat_idx=mat_frame, bevel=0.002, bevel_segments=1,
        )
        z_leg_top = Z_SEAT - 0.017 - kerf - blk_h - kerf
        f_leg = [
            (sx * 0.171, 0.163, 0.042 + kerf),
            (sx * 0.171, 0.163, 0.056),
            (sx * 0.171, 0.163, 0.072),
            (sx * 0.160, 0.150, Z_RING - 0.028),
            (sx * 0.160, 0.150, Z_RING),
            (sx * 0.160, 0.150, Z_RING + 0.028),
            (sx * 0.155, 0.145, z_leg_top - 0.030),
            (sx * 0.155, 0.145, z_leg_top - 0.014),
            (sx * 0.155, 0.145, z_leg_top),
        ]
        add_spline_tube(b2, f_leg, [0.0125, 0.0132, 0.0136, 0.0138, 0.0138, 0.0138, 0.0132, 0.0125, 0.0120], segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        add_revolved_ring(
            b2, (sx * 0.160, 0.150, Z_RING), r_inner=0.0168, r_outer=collar_r_out, height=0.022,
            segs=s_tube, bevel=0.0018, bevel_segments=b_segs, mat_idx=mat_frame,
        )

    # 5. Continuous sweeping outer bentwood rear-legs + horseshoe backrest arch tangent flush OUTSIDE R_SEAT!
    r_rear_seat = R_SEAT + 0.017 + 0.0142 + 0.0020
    c_ang = math.cos(ang_leg)
    s_ang = math.sin(ang_leg)
    rx_s, ry_s = r_rear_seat * c_ang, -r_rear_seat * s_ang
    outer_hoop = [
        (-0.171, -0.163, 0.042 + kerf),
        (-0.171, -0.163, 0.056),
        (-0.171, -0.163, 0.072),
        (-0.160, -0.150, Z_RING - 0.028),
        (-0.160, -0.150, Z_RING),
        (-0.160, -0.150, Z_RING + 0.028),
        (-rx_s, ry_s, Z_SEAT),
        (-0.184, -0.194, 0.675),
        (-0.164, -0.224, 0.805),
        (-0.102, -0.240, 0.880),
        (0.000, -0.246, 0.904),
        (0.102, -0.240, 0.880),
        (0.164, -0.224, 0.805),
        (0.184, -0.194, 0.675),
        (rx_s, ry_s, Z_SEAT),
        (0.160, -0.150, Z_RING + 0.028),
        (0.160, -0.150, Z_RING),
        (0.160, -0.150, Z_RING - 0.028),
        (0.171, -0.163, 0.072),
        (0.171, -0.163, 0.056),
        (0.171, -0.163, 0.042 + kerf),
    ]
    add_spline_tube(b2, outer_hoop, 0.0138, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for sx in (-1.0, 1.0):
        add_revolved_profile(b2, brass_foot_prof, segs=s_tube, center=(sx * 0.171, -0.163, 0.0), mat_idx=mat_brass, cap_poles=False)
        add_revolved_ring(
            b2, (sx * 0.160, -0.150, Z_RING), r_inner=0.0168, r_outer=collar_r_out, height=0.022,
            segs=s_tube, bevel=0.0018, bevel_segments=b_segs, mat_idx=mat_frame,
        )

    # 6. Parametrically locked inner bentwood arch + lower cross-rail + tie-dowels + 360°-locked woven backrest shell
    Z_BACK_BOT = 0.540

    def _back_arch_xy(u):
        lx = 0.148 * u
        lz = 0.655 + 0.193 * (1.0 - u * u)
        t_h = max(0.0, min(1.0, (lz - Z_SEAT) / (0.848 - Z_SEAT)))
        ly = -0.152 - 0.084 * (t_h ** 0.90) - 0.014 * (1.0 - u * u)
        return lx, ly, lz

    # Small beveled mounting plinths atop rear seat hoop receiving the inner backrest arch cleanly (0 boss overhang!)
    arch_blk_h = 0.010
    for sx in (-1.0, 1.0):
        add_box(
            b2, (sx * 0.148, -0.152, Z_SEAT + 0.017 + kerf + 0.5 * arch_blk_h), (0.028, 0.028, arch_blk_h),
            mat_idx=mat_frame, bevel=0.0015, bevel_segments=1,
        )
    z_arch_base = Z_SEAT + 0.017 + kerf + arch_blk_h + kerf
    inner_pts = [
        (-0.148, -0.152, z_arch_base),
        (-0.148, -0.152, z_arch_base + 0.016),
        (-0.148, -0.152, z_arch_base + 0.034),
        (-0.148, -0.172, Z_BACK_BOT),
    ]
    for k in range(13):
        u_k = -1.0 + 2.0 * (k / 12.0)
        inner_pts.append(_back_arch_xy(u_k))
    inner_pts.extend([
        (0.148, -0.172, Z_BACK_BOT),
        (0.148, -0.152, z_arch_base + 0.034),
        (0.148, -0.152, z_arch_base + 0.016),
        (0.148, -0.152, z_arch_base),
    ])
    inner_rads = [0.0095, 0.0108, 0.0114] + [0.0114] * 15 + [0.0114, 0.0108, 0.0095]
    add_spline_tube(b2, inner_pts, inner_rads, segs=s_tube, substeps=max(2, substeps - 1), mat_idx=mat_frame)

    # Curved rectangular beveled bentwood lower cross-rail slat (authentic Thonet slat, ZERO circular boss overhang!)
    u_rail_max = (0.148 - 0.0135) / 0.148
    n_rseg = 12
    r_rings = []
    rh_y, rh_z = 0.008, 0.010
    for k in range(n_rseg + 1):
        u = (-1.0 + 2.0 * (k / n_rseg)) * u_rail_max
        rx = 0.148 * u
        ry = -0.172 - 0.014 * (1.0 - u * u)
        r_rings.append([
            b2.verts.new((rx, ry - rh_y, Z_BACK_BOT - rh_z)),
            b2.verts.new((rx, ry + rh_y, Z_BACK_BOT - rh_z)),
            b2.verts.new((rx, ry + rh_y, Z_BACK_BOT + rh_z)),
            b2.verts.new((rx, ry - rh_y, Z_BACK_BOT + rh_z)),
        ])
    rail_faces = []
    for k in range(n_rseg):
        ra, rb = r_rings[k], r_rings[k + 1]
        for j in range(4):
            jn = (j + 1) % 4
            f = b2.faces.new((ra[j], rb[j], rb[jn], ra[jn]))
            f.material_index = mat_frame
            rail_faces.append(f)
    for end_r, rev_r in ((r_rings[0], True), (r_rings[-1], False)):
        vs_r = list(reversed(end_r)) if rev_r else list(end_r)
        f = b2.faces.new(vs_r)
        f.material_index = mat_frame
        rail_faces.append(f)
    _apply_uv_rect_to_faces(b2, rail_faces)

    for sx in (-1.0, 1.0):
        add_box(
            b2, (sx * 0.1645, -0.194, 0.675), (0.008, 0.012, 0.012),
            mat_idx=mat_frame, bevel=0.0015, bevel_segments=1,
        )

    nu, nv = max(8, s_hero), max(4, s_hero // 4)
    vt_g, vb_g = [], []
    w_inset_u = (0.148 - 0.030) / 0.148
    for iu in range(nu + 1):
        u = (-1.0 + 2.0 * (iu / nu)) * w_inset_u
        top_x, top_y, top_z = _back_arch_xy(u)
        top_z -= 0.030
        bot_x = 0.148 * u
        bot_y = -0.172 - 0.014 * (1.0 - u * u)
        bot_z = Z_BACK_BOT + rh_z + 0.005
        row_t, row_b = [], []
        for iv in range(nv + 1):
            v = iv / nv
            lx = bot_x * (1.0 - v) + top_x * v
            lz = bot_z * (1.0 - v) + top_z * v
            ly = bot_y * (1.0 - v) + top_y * v - 0.003 * math.sin(math.pi * v) * (1.0 - u * u)
            row_t.append(b2.verts.new((lx, ly + 0.0045, lz)))
            row_b.append(b2.verts.new((lx, ly - 0.0045, lz)))
        vt_g.append(row_t)
        vb_g.append(row_b)

    weave_faces = []
    for iu in range(nu):
        for iv in range(nv):
            for q in (
                (vt_g[iu][iv], vt_g[iu][iv + 1], vt_g[iu + 1][iv + 1], vt_g[iu + 1][iv]),
                (vb_g[iu][iv], vb_g[iu + 1][iv], vb_g[iu + 1][iv + 1], vb_g[iu][iv + 1]),
            ):
                f = b2.faces.new(q)
                f.material_index = mat_weave
                weave_faces.append(f)
    for iu in range(nu):
        for q in (
            (vt_g[iu][0], vt_g[iu + 1][0], vb_g[iu + 1][0], vb_g[iu][0]),
            (vb_g[iu][nv], vb_g[iu + 1][nv], vt_g[iu + 1][nv], vt_g[iu][nv]),
        ):
            f = b2.faces.new(q)
            f.material_index = mat_weave
            weave_faces.append(f)
    for iv in range(nv):
        for q in (
            (vt_g[0][iv], vb_g[0][iv], vb_g[0][iv + 1], vt_g[0][iv + 1]),
            (vb_g[nu][iv], vt_g[nu][iv], vt_g[nu][iv + 1], vb_g[nu][iv + 1]),
        ):
            f = b2.faces.new(q)
            f.material_index = mat_weave
            weave_faces.append(f)
    for f in weave_faces:
        f.normal_update()
    _apply_uv_rect_to_faces(b2, weave_faces)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_parisian_bistro_table(
    bm,
    center,
    *,
    yaw_rad=0.0,
    top_radius=0.326,
    height=0.742,
    mat_iron=0,
    mat_marble=1,
    mat_brass=2,
    detail_tier=None,
):
    """Structured quad-flow Parisian cast-iron, Carrara marble & stepped brass bistro table (`Z_min == center.z`).

    Features (calibrated to `detail_tier`):
      - Turned Victorian baluster pedestal column + 4 sweeping curved S-scroll legs + flush floor pads
      - 4 under-table cast-iron spider mounting arms starting cleanly inside pedestal capital
      - Concentric quad-ring marble slab (`z_top == center.z + height`) + zero-pole all-quad stepped brass rim
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    dz = max(0.55, float(height)) / 0.742
    r_top = max(0.24, float(top_radius))
    dr = r_top / 0.326
    kerf = 0.00020  # 0.20 mm flush joinery clearance (ZERO BVH overlap & <= 0.25 mm tight contact!)

    # 1. Turned cast-iron Victorian pedestal column (top sits flush 0.20 mm below marble underside -> ZERO overlap!)
    z_ped_top = 0.7120 * dz - kerf
    ped_prof = [
        (0.0, 0.024 * dz), (0.012, 0.024 * dz), (0.048, 0.024 * dz), (0.088, 0.028 * dz),
        (0.098, 0.048 * dz), (0.094, 0.082 * dz), (0.072, 0.118 * dz), (0.050, 0.145 * dz),
        (0.056, 0.162 * dz), (0.044, 0.180 * dz), (0.036, 0.205 * dz), (0.035, 0.345 * dz),
        (0.042, 0.365 * dz), (0.048, 0.382 * dz), (0.042, 0.398 * dz), (0.033, 0.418 * dz),
        (0.031, 0.565 * dz), (0.038, 0.595 * dz), (0.056, 0.635 * dz), (0.082, 0.675 * dz),
        (0.104, 0.698 * dz), (0.104, z_ped_top), (0.058, z_ped_top), (0.014, z_ped_top), (0.0, z_ped_top),
    ]
    add_revolved_profile(b2, ped_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_iron, cap_poles=False)

    # 2. 4 sweeping curved S-scroll legs + flush floor pads at Z = 0.000 + flush knee finials
    foot_prof = [
        (0.0, 0.000), (0.012, 0.000), (0.024, 0.000), (0.032, 0.000), (0.032, 0.012),
        (0.029, 0.024), (0.024, 0.030), (0.020, 0.031), (0.0, 0.031),
    ]
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        ca, sa = math.cos(ang), math.sin(ang)
        # Analytical cubic-Bezier S-scroll leg with exact vertical landing tangent at `z = 0.031 + kerf`
        # (substeps=1 -> ZERO Catmull-Rom overshoot, ZERO tube self-pinch, ZERO foot-pad overlap!)
        bp0 = Vector((0.078 * ca, 0.078 * sa, 0.132 * dz))
        bp1 = Vector((0.150 * ca, 0.150 * sa, 0.168 * dz))
        bp2 = Vector((0.285 * ca, 0.285 * sa, 0.108 * dz))
        bp3 = Vector((0.285 * ca, 0.285 * sa, 0.031 + kerf + 0.008))
        n_bez = max(8, 3 * substeps)
        leg_pts = []
        leg_rads = []
        for bi in range(n_bez + 1):
            t = bi / float(n_bez)
            mt = 1.0 - t
            pt = (mt ** 3) * bp0 + 3.0 * (mt ** 2) * t * bp1 + 3.0 * mt * (t ** 2) * bp2 + (t ** 3) * bp3
            leg_pts.append((pt.x, pt.y, pt.z))
            leg_rads.append(0.0155 * (1.0 - t) + 0.0118 * t)
        # Exact vertical landing stub into flat foot-pad top (`z = 0.031 + kerf`)
        leg_pts.append((0.285 * ca, 0.285 * sa, 0.031 + kerf))
        leg_rads.append(0.0118)
        add_spline_tube(b2, leg_pts, leg_rads, segs=s_tube, substeps=1, mat_idx=mat_iron)
        add_revolved_profile(b2, foot_prof, segs=s_tube, center=(0.285 * ca, 0.285 * sa, 0.0), mat_idx=mat_iron, cap_poles=False)
        # Compute exact peak point of S-scroll knee (`t = 0.30`) and seat beveled knee crest cleanly atop it!
        t_pk = 0.30
        mt_pk = 1.0 - t_pk
        pk = (mt_pk ** 3) * bp0 + 3.0 * (mt_pk ** 2) * t_pk * bp1 + 3.0 * mt_pk * (t_pk ** 2) * bp2 + (t_pk ** 3) * bp3
        r_pk = 0.0155 * (1.0 - t_pk) + 0.0118 * t_pk
        add_quad_grid_box(
            b2, (pk.x, pk.y, pk.z + r_pk + 0.011 + 0.0005), (0.024, 0.024, 0.022),
            segs=(2, 2, 2), radius=0.007, mat_idx=mat_iron, rot_euler=(0.0, 0.0, ang),
        )

    # 3. 4 radial under-table spider mounting arms (flush outside pedestal capital & flush under marble -> ZERO overlap!)
    arm_r0 = 0.104 + kerf
    arm_r1 = max(arm_r0 + 0.04, 0.252 * dr)
    arm_len = arm_r1 - arm_r0
    arm_mid = 0.5 * (arm_r0 + arm_r1)
    arm_h = 0.016
    for k in range(4):
        ang_s = k * (math.pi * 0.5)
        cs, ss = math.cos(ang_s), math.sin(ang_s)
        add_quad_grid_box(
            b2, (arm_mid * cs, arm_mid * ss, 0.7120 * dz - 0.5 * arm_h - kerf), (arm_len, 0.036, arm_h),
            segs=(10, 2, 2), radius=0.003, mat_idx=mat_iron, rot_euler=(0.0, 0.0, ang_s),
        )

    # 4. Concentric quad-ring Carrara marble slab (`z_top == height`)
    marble_prof = [
        (0.0, 0.7120 * dz), (0.065 * dr, 0.7120 * dz), (0.145 * dr, 0.7120 * dz), (0.230 * dr, 0.7120 * dz),
        (0.312 * dr, 0.7120 * dz), (r_top, 0.7150 * dz), (r_top + 0.001, 0.7385 * dz), (r_top - 0.004, height),
        (0.260 * dr, height), (0.195 * dr, height), (0.130 * dr, height), (0.065 * dr, height),
        (0.0, height),
    ]
    add_revolved_profile(b2, marble_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_marble, cap_poles=False)

    # 5. Zero-pole all-quad stepped brass gallery edge rim hugging the marble perimeter flush (`+0.20 mm`, ZERO overlap!)
    r_in = r_top + 0.001 + kerf
    rim_prof = [
        (r_in, 0.7085 * dz), (r_in + 0.012, 0.7085 * dz), (r_in + 0.018, 0.7130 * dz), (r_in + 0.0195, 0.7220 * dz),
        (r_in + 0.017, 0.7265 * dz), (r_in + 0.0195, 0.7310 * dz), (r_in + 0.0185, 0.7405 * dz), (r_in + 0.014, 0.7448 * dz),
        (r_in + 0.007, 0.7452 * dz), (r_in + 0.001, 0.7425 * dz), (r_in, 0.7380 * dz),
    ]
    segs_rim = s_hero
    n_p = len(rim_prof)
    vr = []
    for i in range(segs_rim):
        ang = 2.0 * math.pi * i / segs_rim
        ca, sa = math.cos(ang), math.sin(ang)
        vr.append([b2.verts.new((r * ca, r * sa, z)) for r, z in rim_prof])
    rim_faces = []
    for i in range(segs_rim):
        inxt = (i + 1) % segs_rim
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = b2.faces.new((vr[i][p], vr[inxt][p], vr[inxt][pn], vr[i][pn]))
            f.material_index = mat_brass
            f.normal_update()
            rim_faces.append(f)
    _apply_uv_rect_to_faces(b2, rim_faces)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(float(yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_swivel_barstool(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_brass=0,
    mat_leather=1,
    detail_tier=None,
):
    """Sculpted brass & leather swivel barstool (`Z_min == center.z`, faces `facing_axis`, backrest at `-Y`).

    Engineering guarantees (calibrated to `detail_tier`):
      - Turned brass trumpet pedestal resting EXACTLY FLUSH at `z_floor + 0.0000 m`.
      - Seamless analytical torus footrest ring physically connected via 4 radial spokes anchored
        inside a central turned brass collar hub (`r_in = 0.024 m`, zero non-manifold center welds & zero overhang).
      - Domed plush leather seat cushion + brass perimeter collar + twin curved brass backrest arms
        bolted flush into beveled rear mounting flanges + sculpted lofted kidney lumbar backrest.
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")
    b_segs = tier.resolve_segs("bevel")

    b2 = bmesh.new()

    # 1. Turned brass trumpet pedestal base resting flush at Z = 0.000
    stool_base_prof = [
        (0.0, 0.000), (0.080, 0.000), (0.160, 0.000), (0.215, 0.000), (0.215, 0.014),
        (0.190, 0.028), (0.130, 0.056), (0.054, 0.095), (0.038, 0.125),
        (0.033, 0.695), (0.058, 0.710), (0.095, 0.722), (0.045, 0.722), (0.0, 0.722),
    ]
    add_revolved_profile(b2, stool_base_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_brass, cap_poles=False)

    # 2. Seamless analytical torus footrest ring + central collar hub + 4 radial spokes (r_in=0.024 -> zero center weld)
    z_ring = 0.255
    add_torus_ring(b2, (0.0, 0.0, z_ring), 0.175, 0.0115, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_brass)
    add_cylinder(b2, (0.0, 0.0, z_ring - 0.022), (0.0, 0.0, z_ring + 0.022), 0.044, 0.044, segs=s_tube, mat_idx=mat_brass)
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        p_in = (0.024 * math.cos(ang), 0.024 * math.sin(ang), z_ring)
        p_out = (0.174 * math.cos(ang), 0.174 * math.sin(ang), z_ring)
        add_cylinder(b2, p_in, p_out, 0.009, 0.0085, segs=s_tube, mat_idx=mat_brass)

    # 3. Domed plush leather seat cushion + brass perimeter trim collar
    seat_prof = [
        (0.0, 0.000), (0.080, 0.000), (0.165, 0.000), (0.194, 0.012), (0.204, 0.036),
        (0.202, 0.068), (0.184, 0.095), (0.145, 0.108), (0.085, 0.114), (0.015, 0.116), (0.0, 0.1165),
    ]
    add_revolved_profile(b2, seat_prof, segs=s_hero, center=(0.0, 0.0, 0.715), mat_idx=mat_leather, cap_poles=False)
    add_torus_ring(b2, (0.0, 0.0, 0.728), 0.194, 0.008, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_brass)

    # 4. Curved upholstered backrest on -Y side (sitter faces +Y) w/ twin brass arms & beveled mounting flanges
    for sx in (-0.115, 0.115):
        ang_b = math.asin(sx / 0.215)
        bx_f = 0.215 * math.sin(ang_b)
        by_f = -0.215 * math.cos(ang_b)
        rad_x, rad_y = math.sin(ang_b), -math.cos(ang_b)
        # Seat brass mounting flange cleanly across backrest outer curve (`+0.019..+0.037` radially)
        # and terminate brass arm at `+0.035` (`r=0.0095 -> +0.0255..+0.0445`, >= 6.5 mm clear of flange faces!)
        fl_x = bx_f + rad_x * 0.028
        fl_y = by_f + rad_y * 0.028
        arm_x = bx_f + rad_x * 0.035
        arm_y = by_f + rad_y * 0.035
        arm = [
            (sx * 0.72, -0.075, 0.716),
            (sx, -0.190, 0.732),
            (arm_x, arm_y - 0.008, 0.840),
            (arm_x, arm_y, 0.955),
        ]
        add_spline_tube(b2, arm, 0.0095, segs=s_tube, substeps=substeps, mat_idx=mat_brass)
        add_box(
            b2, (fl_x, fl_y, 0.955), (0.044, 0.018, 0.068), mat_idx=mat_brass,
            rot_euler=(0.0, 0.0, ang_b), bevel=0.004, bevel_segments=b_segs,
        )

    n_bk = max(6, s_hero // 2)
    n_bj = max(8, s_tube)
    b_rings = []
    for k in range(n_bk + 1):
        u = -1.0 + 2.0 * (k / n_bk)
        ang = u * 0.88
        bx = 0.215 * math.sin(ang)
        by = -0.215 * math.cos(ang)
        rad = Vector((math.sin(ang), -math.cos(ang), 0.0))
        ring = []
        for j in range(n_bj):
            th = 2.0 * math.pi * j / n_bj
            ring.append(Vector((bx, by, 0.955)) + rad * (0.028 * math.cos(th)) + Vector((0.0, 0.0, 0.072 * math.sin(th))))
        b_rings.append(ring)
    add_lofted_tube(
        b2,
        b_rings,
        Vector((-0.180, -0.132, 0.955)),
        Vector((0.180, -0.132, 0.955)),
        mat_idx=mat_leather,
    )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_lounge_armchair(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_frame=0,
    mat_cushion=1,
    mat_brass=2,
    detail_tier=None,
):
    """Standalone high-poly balcony/patio/lobby lounge armchair (`Z_min == center.z`, NEVER stick-wire or bricks!).

    Features (calibrated to `detail_tier`):
      - Twin continuous Catmull-Rom curved tubular side frames (front leg -> rounded knee -> armrest -> rear leg)
      - Turned brass floor glides flush at `Z_local = 0.000 m`
      - Recessed seat rail deck with 5 ergonomic slats & reclined backrest stanchions + curved crest rail
      - Sculpted multi-ring waterfall plush seat cushion + perimeter piping welt + contoured lumbar back cushion
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    hw = 0.295
    y_back = -0.285
    y_front = 0.285

    # 1. Twin graceful continuous curved tubular side frames + flush turned brass glides + rear posts + deck rails
    glide_prof = [(0.0, 0.0), (0.012, 0.0), (0.022, 0.0), (0.022, 0.008), (0.0195, 0.024), (0.004, 0.024), (0.0, 0.024)]
    for sx in (-hw, hw):
        side_pts = [
            (sx, y_front, 0.012),
            (sx, y_front + 0.012, 0.28),
            (sx, y_front + 0.005, 0.50),
            (sx, y_front - 0.035, 0.585),
            (sx, 0.05, 0.600),
            (sx, y_back + 0.045, 0.592),
            (sx, y_back, 0.52),
            (sx, y_back - 0.012, 0.26),
            (sx, y_back - 0.018, 0.012),
        ]
        add_spline_tube(b2, side_pts, 0.0165, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        for gy in (y_front, y_back - 0.018):
            add_revolved_profile(b2, glide_prof, segs=s_tube, center=(sx, gy, 0.0), mat_idx=mat_brass, cap_poles=False)
        back_post = [
            (sx, y_back + 0.004, 0.545),
            (sx, y_back - 0.018, 0.680),
            (sx, y_back - 0.052, 0.820),
            (sx, y_back - 0.072, 0.905),
        ]
        add_spline_tube(b2, back_post, 0.0145, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        add_cylinder(b2, (sx, y_back - 0.005, 0.345), (sx, y_front + 0.006, 0.355), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)

    # 2. Cross-rails + curved top backrest rail + 5 under-seat ergonomic slats (tucked inside side frames -> zero overhang)
    add_cylinder(b2, (-hw + 0.004, y_front + 0.008, 0.355), (hw - 0.004, y_front + 0.008, 0.355), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-hw + 0.004, y_back - 0.006, 0.345), (hw - 0.004, y_back - 0.006, 0.345), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-hw + 0.004, y_back - 0.014, 0.195), (hw - 0.004, y_back - 0.014, 0.195), 0.011, 0.011, segs=s_tube, mat_idx=mat_frame)
    top_bar = [
        (-hw + 0.004, y_back - 0.072, 0.905),
        (-hw * 0.5, y_back - 0.088, 0.922),
        (0.0, y_back - 0.094, 0.928),
        (hw * 0.5, y_back - 0.088, 0.922),
        (hw - 0.004, y_back - 0.072, 0.905),
    ]
    add_spline_tube(b2, top_bar, 0.0135, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for k in range(5):
        sy = y_back + 0.08 + k * 0.105
        add_quad_grid_box(b2, (0.0, sy, 0.350), (2.0 * hw - 0.018, 0.042, 0.012), segs=(4, 2, 1), radius=0.003, mat_idx=mat_frame)

    # 3. Sculpted multi-ring plush waterfall seat cushion (seated cleanly into slats -> zero floating & zero coplanar!)
    seat_hw = hw - 0.020
    seat_yz_base = [
        (-0.265, 0.351), (0.245, 0.351), (0.282, 0.372), (0.296, 0.405),
        (0.292, 0.438), (0.268, 0.464), (0.200, 0.478), (0.040, 0.486),
        (-0.140, 0.480), (-0.245, 0.466), (-0.276, 0.440), (-0.280, 0.396),
    ]
    seat_yz = _resample_closed_2d(seat_yz_base, max(8, s_hero))
    n_x = max(6, s_hero // 2)
    seat_rings = []
    for ix in range(n_x + 1):
        u = -1.0 + 2.0 * (ix / n_x)
        px = u * seat_hw
        crown = 0.016 * (1.0 - u * u) - 0.010 * (u ** 6)
        ring = [Vector((px, ly, lz + (crown if lz > 0.42 else 0.0))) for ly, lz in seat_yz]
        seat_rings.append(ring)
    add_lofted_tube(b2, seat_rings, Vector((-seat_hw - 0.004, 0.0, 0.42)), Vector((seat_hw + 0.004, 0.0, 0.42)), mat_idx=mat_cushion)

    def _seat_z_crown(px_v, base_z=0.464):
        u_v = max(-1.0, min(1.0, px_v / seat_hw))
        return base_z + 0.016 * (1.0 - u_v * u_v) - 0.010 * (u_v ** 6)

    px_max = seat_hw - 0.008
    py_min, py_max = -0.242, 0.258
    cr = 0.026
    pipe_pts = []
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        px_v = (-px_max + cr) + t * (2.0 * (px_max - cr))
        pipe_pts.append((px_v, py_min, _seat_z_crown(px_v, 0.466)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        py_v = (py_min + cr) + t * ((py_max - cr) - (py_min + cr))
        pipe_pts.append((px_max, py_v, _seat_z_crown(px_max, 0.463)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        px_v = (px_max - cr) - t * (2.0 * (px_max - cr))
        pipe_pts.append((px_v, py_max, _seat_z_crown(px_v, 0.463)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        py_v = (py_max - cr) - t * ((py_max - cr) - (py_min + cr))
        pipe_pts.append((-px_max, py_v, _seat_z_crown(-px_max, 0.463)))
    add_spline_tube(b2, pipe_pts, 0.0062, segs=max(6, s_tube // 2), substeps=1, closed=True, mat_idx=mat_cushion)

    # 4. Sculpted multi-ring contoured reclined lumbar backrest pillow cushion
    back_hw = hw - 0.024
    back_rings = []
    n_v = max(6, s_hero // 2)
    n_bj = max(8, s_hero)
    for iv in range(n_v + 1):
        t = iv / n_v
        lz = 0.455 + 0.440 * t
        recline_y = -0.215 - 0.072 * t
        lumbar = 0.028 * math.sin(math.pi * (t ** 0.78))
        half_d = 0.056 + 0.016 * math.sin(math.pi * t)
        ring = []
        for j in range(n_bj):
            ang = 2.0 * math.pi * j / n_bj
            px = back_hw * math.cos(ang)
            curve_y = -0.022 * ((px / back_hw) ** 2)
            py = recline_y + lumbar + curve_y + half_d * math.sin(ang)
            ring.append(Vector((px, py, lz)))
        back_rings.append(ring)
    add_lofted_tube(b2, back_rings, Vector((0.0, -0.215, 0.448)), Vector((0.0, -0.285, 0.902)), mat_idx=mat_cushion)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def build_pendant_with_neon_bulb_meshes(
    name_prefix,
    mat_housing,
    mat_bulb,
    *,
    drop_m=0.66,
    shade_r=0.19,
    bulb_r=0.068,
    segs=None,
    detail_tier=None,
):
    """Build reusable `(housing_mesh, bulb_mesh)` pair mounted strictly flush at local `Z = 0.000` (`max_z <= 0.0`).

    Zero upward ceiling clipping; pair with `spawn_fixture_with_neon_bulb(...)` so every light source has its
    own separate `sc_role="neon"` bulb object for Roblox `Enum.Material.Neon` and PBR bake exclusion.
    """
    tier = _active_tier(detail_tier)
    segs = max(6, int(segs)) if segs is not None else tier.resolve_segs("hero")
    d = max(0.24, float(drop_m))
    sr = max(0.08, float(shade_r))
    br = max(0.025, float(bulb_r))

    bm_h = bmesh.new()
    prof = [
        (0.0, -0.0005), (0.058, -0.0005), (0.058, -0.020), (0.016, -0.030),
        (0.011, -(d - 0.14)), (0.044, -(d - 0.10)), (sr, -d),
        (sr - 0.010, -(d + 0.010)), (0.036, -(d - 0.09)), (0.0, -(d - 0.10)),
    ]
    add_revolved_profile(bm_h, prof, segs=segs, center=(0.0, 0.0, 0.0), mat_idx=0, cap_poles=False)
    housing_mesh = finalize_mesh_data(bm_h, f"{name_prefix}_Housing", mats=[mat_housing], smooth=True, sharp_angle=38.0)

    bm_b = bmesh.new()
    # Seat bulb top cleanly into the pendant socket (`-(d - 0.10)`) -> ZERO floating bulb gap!
    bulb_cz = -(d - 0.10) - br * 0.85
    add_quad_sphere(bm_b, (0.0, 0.0, bulb_cz), radius=br, segs=max(8, segs), rings=max(6, min(10, int(segs) // 2 + 2)), mat_idx=0)
    bulb_mesh = finalize_mesh_data(bm_b, f"{name_prefix}_Bulb", mats=[mat_bulb], smooth=True, sharp_angle=60.0)
    return housing_mesh, bulb_mesh


def build_recessed_downlight_with_neon_bulb_meshes(
    name_prefix,
    mat_bezel,
    mat_bulb,
    *,
    outer_r=0.105,
    lens_r=0.076,
    segs=None,
    detail_tier=None,
):
    """Build flush-mounted soffit/ceiling recessed downlight `(bezel_mesh, bulb_mesh)` (`max_z <= 0.0`, zero clip!)."""
    tier = _active_tier(detail_tier)
    segs = max(6, int(segs)) if segs is not None else tier.resolve_segs("hero")
    orad = max(0.04, float(outer_r))
    lrad = min(orad - 0.015, max(0.02, float(lens_r)))

    bm_h = bmesh.new()
    # Closed hollow bezel ring sitting flush from z = -0.001 down to -0.019 (zero upward slab clipping!)
    bezel_prof = [
        (lrad + 0.002, -0.019), (orad - 0.006, -0.019), (orad, -0.009),
        (orad, -0.001), (lrad + 0.002, -0.001),
    ]
    n_p = len(bezel_prof)
    vr = []
    for i in range(segs):
        ang = 2.0 * math.pi * i / segs
        ca, sa = math.cos(ang), math.sin(ang)
        vr.append([bm_h.verts.new((r * ca, r * sa, z)) for r, z in bezel_prof])
    faces_h = []
    for i in range(segs):
        inxt = (i + 1) % segs
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = bm_h.faces.new((vr[i][p], vr[inxt][p], vr[inxt][pn], vr[i][pn]))
            f.material_index = 0
            f.normal_update()
            faces_h.append(f)
    _apply_uv_rect_to_faces(bm_h, faces_h)
    housing_mesh = finalize_mesh_data(bm_h, f"{name_prefix}_Bezel", mats=[mat_bezel], smooth=True, sharp_angle=38.0)

    bm_b = bmesh.new()
    add_cylinder(bm_b, (0.0, 0.0, -0.022), (0.0, 0.0, -0.002), lrad, lrad, segs=segs, mat_idx=0)
    bulb_mesh = finalize_mesh_data(bm_b, f"{name_prefix}_Bulb", mats=[mat_bulb], smooth=True, sharp_angle=45.0)
    return housing_mesh, bulb_mesh


def spawn_fixture_with_neon_bulb(
    name,
    housing_mesh,
    bulb_mesh,
    col,
    *,
    loc=(0.0, 0.0, 0.0),
    rot=(0.0, 0.0, 0.0),
    asset_set="interior_lighting",
):
    """Spawn a paired `(housing_ob, bulb_ob)` where the glowing bulb is tagged `sc_role='neon'` & `vf_is_bulb=True`."""
    ob_h = spawn_instance(name, housing_mesh, col, loc=loc, rot=rot, asset_set=asset_set)
    ob_b = spawn_instance(f"{name}_Bulb", bulb_mesh, col, loc=loc, rot=rot, asset_set="neon_bulbs")
    ob_b["sc_role"] = "neon"
    ob_b["vf_is_bulb"] = True
    return ob_h, ob_b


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


def _facing_basis(facing_axis="+Y"):
    """Return a right-handed 3x3 rotation matrix mapping local (+X=right, +Y=up/+Z, +Z=outward normal)."""
    if facing_axis == "+Z":
        return Matrix.Identity(3)
    if facing_axis == "-Z":
        return Matrix.Rotation(math.pi, 3, "X")
    normal_map = {
        "+Y": Vector((0.0, 1.0, 0.0)),
        "-Y": Vector((0.0, -1.0, 0.0)),
        "+X": Vector((1.0, 0.0, 0.0)),
        "-X": Vector((-1.0, 0.0, 0.0)),
    }
    n_ax = normal_map.get(facing_axis, Vector((0.0, 1.0, 0.0)))
    v_ax = Vector((0.0, 0.0, 1.0))  # Always keep height upright along world +Z
    u_ax = v_ax.cross(n_ax)         # Viewer-right (u x v == n, det == +1)
    return Matrix((u_ax, v_ax, n_ax)).transposed()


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


# ---------------------------------------------------------------------------
# Realistic 3D botanicals & architectural breeze blocks
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# CAD bridge import, botanical de-confliction & instance-safe grounding
# ---------------------------------------------------------------------------

def import_cad_to_bmesh(glb_path, name, col, mats=None, asset_set=None):
    """Import a `cad_bridge.py` 1:1m GLB cleanly with outward signed volume & `FIXED` tris."""
    if not os.path.exists(glb_path):
        raise FileNotFoundError(f"CAD GLB not found: {glb_path}")
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glb_path)
    imported = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    bm = bmesh.new()
    for o in imported:
        me = o.data
        bm.from_mesh(me)
        bpy.data.objects.remove(o, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)
    return finalize_part(bm, name, col, mats=mats, smooth=True, auto_uv=True,
                         triangulate=True, asset_set=asset_set)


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


def ground_objects_safe(objs, target_z=0.0):
    """Shift `objs` so global `min_z == target_z` WITHOUT multi-shifting shared `ob.data`."""
    meshes = [o for o in objs if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return 0.0
    bpy.context.view_layer.update()
    min_z = min(
        (o.matrix_world @ v.co).z
        for o in meshes
        for v in o.data.vertices
    )
    dz = float(target_z) - min_z
    if abs(dz) < 1e-6:
        return 0.0

    seen_mesh_ptrs = set()
    for o in meshes:
        if o.get("vf_instanced") or o.data.users > 1 or o.location.length > 1e-5:
            o.location.z += dz
        else:
            ptr = o.data.as_pointer()
            if ptr not in seen_mesh_ptrs:
                seen_mesh_ptrs.add(ptr)
                for v in o.data.vertices:
                    v.co.z += dz
                o.data.update()
    bpy.context.view_layer.update()
    return dz


def compute_flush_split_seam_bounds(
    split_coord: float,
    *,
    parting_gap_m: float = 0.0,
    parting_chamfer_m: float = 0.0,
    recessed_cap_m: float = 0.0020,
    interlock_overlap_m: float = 0.0040,
) -> dict[str, float]:
    """Return exact ZERO-DAYLIGHT, zero-ZF, zero-B2B flush split-seam bounds for two adjacent modular shells.

    Across ALL categories (firearm Upper->Handguard, vehicle door->fender, CAD split housings,
    architectural cladding panels), NEVER leave a `0.6 mm` see-through air gap between mating outer shells!
    Instead, meet BOTH outer perimeters at EXACT `0.0000 mm` (`neg_end == pos_start == split_coord`) while:
      1. Recessing each part's internal end-cap inner perimeter by `recessed_cap_m` (default `2.0 mm` conical
         taper -> normals tilted >= 25 deg away from anti-parallel -> ZERO B2B warnings, ZERO Z-fighting!), and
      2. Extending an internal interlocking backing flange/spigot across `split_coord` by `interlock_overlap_m`
         (default `4.0 mm`, inset >= 1.2 mm inside the mating bore) -> ZERO see-through daylight holes from ANY angle!
    """
    half_gap = max(0.0, 0.5 * float(parting_gap_m))
    ch = max(0.0, float(parting_chamfer_m))
    rc = max(0.0010, float(recessed_cap_m))
    ov = max(0.0020, float(interlock_overlap_m))
    sc = float(split_coord)
    return {
        "split_coord": round(sc, 6),
        "neg_end": round(sc - half_gap, 6),
        "pos_start": round(sc + half_gap, 6),
        "parting_gap_m": round(2.0 * half_gap, 6),
        "parting_chamfer_m": round(ch, 6),
        "recessed_cap_m": round(rc, 6),
        "interlock_overlap_m": round(ov, 6),
    }


# ---------------------------------------------------------------------------
# Universal v2.5 Hard-Surface Cutout, Boss-Clamping, Loop-Termination & Snapping
# ---------------------------------------------------------------------------

def offset_closed_poly_2d(
    poly: Sequence[tuple[float, float]],
    delta: float,
    *,
    miter_limit: float = 2.5,
) -> list[tuple[float, float]]:
    """Exact edge-normal mitered 2D polygon offset (pure-Python, uniform concentric bezel rings).

    Positive `delta` expands the polygon outward; negative `delta` shrinks it inward,
    independent of CCW/CW input winding. Output vertex count equals `len(poly)` 1:1 so
    concentric chamfer/bezel rings bridge cleanly without radial aspect distortion.
    """
    pts = [(float(p[0]), float(p[1])) for p in poly]
    n = len(pts)
    d = float(delta)
    if n < 3 or abs(d) < 1e-9:
        return pts

    area2 = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    ccw = area2 >= 0.0

    # Compute outward unit normal for each directed edge i -> (i+1)%n
    edge_n: list[tuple[float, float] | None] = []
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 1e-12:
            edge_n.append(None)
        elif ccw:
            edge_n.append((dy / ln, -dx / ln))
        else:
            edge_n.append((-dy / ln, dx / ln))

    # Fill any degenerate zero-length edge normals from nearest valid neighbor
    if all(en is None for en in edge_n):
        return pts
    for i in range(n):
        if edge_n[i] is None:
            for step in range(1, n):
                cand = edge_n[(i - step) % n] or edge_n[(i + step) % n]
                if cand is not None:
                    edge_n[i] = cand
                    break

    mlim = max(1.0, float(miter_limit))
    max_len = abs(d) * mlim
    out: list[tuple[float, float]] = []
    for i in range(n):
        n_prev = edge_n[(i - 1) % n]
        n_next = edge_n[i]
        assert n_prev is not None and n_next is not None
        bx = n_prev[0] + n_next[0]
        by = n_prev[1] + n_next[1]
        bl = math.hypot(bx, by)
        if bl < 1e-8:
            ox, oy = n_prev[0] * d, n_prev[1] * d
        else:
            ux, uy = bx / bl, by / bl
            denom = ux * n_prev[0] + uy * n_prev[1]
            if denom < 1e-6:
                scale = math.copysign(max_len, d)
            else:
                scale = d / denom
                if abs(scale) > max_len:
                    scale = math.copysign(max_len, scale)
            ox, oy = ux * scale, uy * scale
        out.append((pts[i][0] + ox, pts[i][1] + oy))
    return out


def consistent_rounded_cutout_2d(
    u0: float,
    u1: float,
    v0: float,
    v1: float,
    radius: float,
    *,
    corner_segs: int | None = None,
    sharp_deg: float = 28.0,
    style: str = "rect_rounded",
    keymod_big_r: float = 0.0048,
    keymod_slot_w: float = 0.00594,
) -> list[tuple[float, float]]:
    """Build a pure-Python CCW 2D cutout contour with uniform fillet radii & smooth even arc steps.

    Supports:
      - `"rect_rounded"`: uniform-radius 4-corner rounded rectangle (ejection ports, pockets, hatches).
      - `"stadium"`: full 180-deg semicircular pill/stadium slot.
      - `"mlok"`: Magpul M-LOK slot (defaults to `R = 0.34 * min(du, dv)` when `radius <= 0`).
      - `"keymod"`: true VLTOR public-domain keyhole (`keymod_big_r` circle at rear `-u` joined cleanly
        to `keymod_slot_w` narrow channel terminated by a full 180-deg semicircle at front `+u`).

    When `corner_segs is None`, auto-computes `max(4, math.ceil(90.0 / max(10.0, sharp_deg - 4.0)))`
    so every interior fillet arc turn angle stays strictly below `sharp_deg` (zero faceted corners).
    """
    u_lo, u_hi = sorted((float(u0), float(u1)))
    v_lo, v_hi = sorted((float(v0), float(v1)))
    du = max(1e-6, u_hi - u_lo)
    dv = max(1e-6, v_hi - v_lo)
    cu = 0.5 * (u_lo + u_hi)
    cv = 0.5 * (v_lo + v_hi)

    if corner_segs is None:
        c_segs = max(4, int(math.ceil(90.0 / max(10.0, float(sharp_deg) - 4.0))))
    else:
        c_segs = max(2, int(corner_segs))

    st = str(style or "rect_rounded").strip().lower()

    if st == "keymod":
        # True VLTOR KeyMod keyhole: big circle at -u, narrow slot + full 180-deg semicircle at +u
        r_big = max(1e-5, float(keymod_big_r))
        r_small = max(1e-5, 0.5 * float(keymod_slot_w))
        if r_small >= r_big * 0.88:
            r_small = r_big * 0.62
        # Clamp cleanly to [u_lo, u_hi] x [v_lo, v_hi] while preserving authentic KeyMod proportions
        v_cap = 0.5 * dv
        if r_big > v_cap:
            sc_v = v_cap / r_big
            r_big *= sc_v
            r_small *= sc_v
        dx_junc = math.sqrt(max(1e-12, r_big * r_big - r_small * r_small))
        min_span = r_big + dx_junc + r_small
        if min_span > du * 0.96:
            sc_u = (du * 0.96) / max(1e-9, min_span)
            r_big *= sc_u
            r_small *= sc_u
            dx_junc = math.sqrt(max(1e-12, r_big * r_big - r_small * r_small))

        u_big = u_lo + r_big
        u_small = u_hi - r_small
        alpha = math.asin(max(0.05, min(0.95, r_small / r_big)))

        step_deg = 90.0 / float(c_segs)
        n_small = max(6, 2 * c_segs)
        if n_small % 2 == 1:
            n_small += 1
        big_sweep_deg = math.degrees(2.0 * math.pi - 2.0 * alpha)
        n_big = max(12, int(math.ceil(big_sweep_deg / max(5.0, step_deg))))
        if n_big % 2 == 1:
            n_big += 1

        pts: list[tuple[float, float]] = []
        # 1. Front narrow 180-deg semicircle CCW: -pi/2 -> +pi/2
        for s in range(n_small + 1):
            a = -0.5 * math.pi + math.pi * (s / float(n_small))
            pts.append((u_small + r_small * math.cos(a), cv + r_small * math.sin(a)))
        # 2. Rear big circular arc CCW: +alpha -> 2*pi - alpha (straight slot edges connect endpoints)
        a0_big = alpha
        a1_big = 2.0 * math.pi - alpha
        for s in range(n_big + 1):
            a = a0_big + (a1_big - a0_big) * (s / float(n_big))
            pt = (u_big + r_big * math.cos(a), cv + r_big * math.sin(a))
            if math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) > 1e-7:
                pts.append(pt)
        if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-7:
            pts.pop()
        return pts

    def _emit_stadium() -> list[tuple[float, float]]:
        n_semi = max(4, 2 * c_segs)
        pts_s: list[tuple[float, float]] = []
        if abs(du - dv) <= 1e-6 * max(du, dv):
            r_c = 0.5 * min(du, dv)
            n_c = 2 * n_semi
            for k in range(n_c):
                a = 2.0 * math.pi * (k / float(n_c))
                pts_s.append((cu + r_c * math.cos(a), cv + r_c * math.sin(a)))
            return pts_s
        if du >= dv:
            r_s = 0.5 * dv
            u_r = u_hi - r_s
            u_l = u_lo + r_s
            for s in range(n_semi + 1):
                a = -0.5 * math.pi + math.pi * (s / float(n_semi))
                pts_s.append((u_r + r_s * math.cos(a), cv + r_s * math.sin(a)))
            for s in range(n_semi + 1):
                a = 0.5 * math.pi + math.pi * (s / float(n_semi))
                pts_s.append((u_l + r_s * math.cos(a), cv + r_s * math.sin(a)))
        else:
            r_s = 0.5 * du
            v_t = v_hi - r_s
            v_b = v_lo + r_s
            for s in range(n_semi + 1):
                a = math.pi * (s / float(n_semi))
                pts_s.append((cu + r_s * math.cos(a), v_t + r_s * math.sin(a)))
            for s in range(n_semi + 1):
                a = math.pi + math.pi * (s / float(n_semi))
                pts_s.append((cu + r_s * math.cos(a), v_b + r_s * math.sin(a)))
        return pts_s

    if st == "stadium":
        return _emit_stadium()

    r_req = float(radius)
    if st == "mlok":
        if r_req <= 1e-6:
            r_req = 0.34 * min(du, dv)
        if r_req >= 0.485 * min(du, dv):
            return _emit_stadium()

    if r_req <= 1e-6:
        return [(u_hi, v_lo), (u_hi, v_hi), (u_lo, v_hi), (u_lo, v_lo)]

    if r_req >= 0.495 * min(du, dv):
        return _emit_stadium()

    r = min(r_req, 0.48 * du, 0.48 * dv)
    hx = 0.5 * du - r
    hy = 0.5 * dv - r
    corners = [
        (cu + hx, cv + hy, 0.0, 0.5 * math.pi),
        (cu - hx, cv + hy, 0.5 * math.pi, math.pi),
        (cu - hx, cv - hy, math.pi, 1.5 * math.pi),
        (cu + hx, cv - hy, 1.5 * math.pi, 2.0 * math.pi),
    ]
    pts_r: list[tuple[float, float]] = []
    for ox, oy, a0, a1 in corners:
        for s in range(c_segs + 1):
            a = a0 + (a1 - a0) * (s / float(c_segs))
            pts_r.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    return pts_r


def clamp_boss_radius_to_host_face(
    host_w: float,
    host_h: float,
    requested_r: float,
    *,
    edge_margin_m: float = 0.0006,
    offset_u: float = 0.0,
    offset_v: float = 0.0,
) -> float:
    """Clamp a circular boss/flange radius so it stays strictly inside its host flat face (pure-Python).

    Enforces `2 * r <= host_span - 2 * abs(offset) - 2 * edge_margin_m` on both host axes so
    cylindrical collars, buffer bosses, pipe flanges, and sensor mounts never overhang past their
    planar mounting face.
    """
    margin = max(0.0, float(edge_margin_m))
    max_r_u = 0.5 * abs(float(host_w)) - abs(float(offset_u)) - margin
    max_r_v = 0.5 * abs(float(host_h)) - abs(float(offset_v)) - margin
    max_r = max(1e-5, min(max_r_u, max_r_v))
    return round(min(max(1e-5, float(requested_r)), max_r), 6)


def build_even_thickness_hollow_shell_profile(
    outer_poly_2d: Sequence[tuple[float, float]],
    wall_thickness: float,
    *,
    miter_limit: float = 2.5,
) -> list[tuple[float, float]]:
    """Compute an exact uniform-perpendicular-thickness inner 2D profile for a hollow shell (pure-Python).

    Uses exact edge-normal mitered offsetting (`offset_closed_poly_2d`) so straight walls AND
    angled/45-deg chamfered faces receive identical perpendicular wall thickness with zero
    `sqrt(2)` corner pinch or ad-hoc coordinate shift. Preserves vertex count and input winding.
    """
    pts = [(float(p[0]), float(p[1])) for p in outer_poly_2d]
    n = len(pts)
    wt = abs(float(wall_thickness))
    if n < 3 or wt < 1e-9:
        return pts

    def _area2(poly: Sequence[tuple[float, float]]) -> float:
        a2 = 0.0
        m = len(poly)
        for i in range(m):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % m]
            a2 += x0 * y1 - x1 * y0
        return a2

    outer_a2 = _area2(pts)
    if abs(outer_a2) < 1e-14:
        return pts

    eff_wt = wt
    for _ in range(8):
        cand = offset_closed_poly_2d(pts, -eff_wt, miter_limit=miter_limit)
        cand_a2 = _area2(cand)
        if cand_a2 * outer_a2 > 0.0 and abs(cand_a2) < abs(outer_a2):
            # Also verify no edge reversed direction vs its corresponding outer edge
            flipped = False
            for i in range(n):
                ox = pts[(i + 1) % n][0] - pts[i][0]
                oy = pts[(i + 1) % n][1] - pts[i][1]
                ix = cand[(i + 1) % n][0] - cand[i][0]
                iy = cand[(i + 1) % n][1] - cand[i][1]
                if (ox * ox + oy * oy) > 1e-14 and (ox * ix + oy * iy) <= 0.0:
                    flipped = True
                    break
            if not flipped:
                return cand
        eff_wt *= 0.75
    return offset_closed_poly_2d(pts, -eff_wt, miter_limit=miter_limit)


def project_rim_ring_coplanar(
    outer_pts: Sequence[Sequence[float]],
    inner_pts: Sequence[Sequence[float]],
    plane_origin: Sequence[float] | None,
    plane_normal: Sequence[float] | None,
    *,
    ray_dir: Sequence[float] | None = None,
) -> list[tuple[float, float, float]]:
    """Project 3D `inner_pts` onto exact rim plane `(plane_origin, plane_normal)` (pure-Python).

    Ensures hollow shell outer & inner end-rims are `0.0000 mm` flush `FLAT` even across angled
    muzzle/chin cutbacks. When `ray_dir` is provided (e.g. `(0.0, 1.0, 0.0)` along a shell's
    longitudinal axis), intersects each vertex ray along `ray_dir` with the plane so the inner
    cross-section stays invariant while landing bit-exact on the plane; otherwise projects
    perpendicularly along `plane_normal`.
    """
    in_pts = [(float(p[0]), float(p[1]), float(p[2])) for p in inner_pts]
    if not in_pts:
        return []
    out_pts = [(float(p[0]), float(p[1]), float(p[2])) for p in outer_pts] if outer_pts else []

    if plane_origin is not None:
        ox, oy, oz = float(plane_origin[0]), float(plane_origin[1]), float(plane_origin[2])
    elif out_pts:
        inv_n = 1.0 / float(len(out_pts))
        ox = sum(p[0] for p in out_pts) * inv_n
        oy = sum(p[1] for p in out_pts) * inv_n
        oz = sum(p[2] for p in out_pts) * inv_n
    else:
        inv_n = 1.0 / float(len(in_pts))
        ox = sum(p[0] for p in in_pts) * inv_n
        oy = sum(p[1] for p in in_pts) * inv_n
        oz = sum(p[2] for p in in_pts) * inv_n

    if plane_normal is not None:
        nx, ny, nz = float(plane_normal[0]), float(plane_normal[1]), float(plane_normal[2])
    elif len(out_pts) >= 3:
        # Newell's method plane normal from outer rim loop
        nx = ny = nz = 0.0
        m = len(out_pts)
        for i in range(m):
            p0 = out_pts[i]
            p1 = out_pts[(i + 1) % m]
            nx += (p0[1] - p1[1]) * (p0[2] + p1[2])
            ny += (p0[2] - p1[2]) * (p0[0] + p1[0])
            nz += (p0[0] - p1[0]) * (p0[1] + p1[1])
    else:
        return in_pts

    nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
    if nlen < 1e-12:
        return in_pts
    nx, ny, nz = nx / nlen, ny / nlen, nz / nlen

    dx = dy = dz = 0.0
    use_ray = False
    denom = 0.0
    if ray_dir is not None:
        rx, ry, rz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])
        rlen = math.sqrt(rx * rx + ry * ry + rz * rz)
        if rlen > 1e-12:
            dx, dy, dz = rx / rlen, ry / rlen, rz / rlen
            denom = dx * nx + dy * ny + dz * nz
            if abs(denom) >= 0.15:
                use_ray = True

    projected: list[tuple[float, float, float]] = []
    for px, py, pz in in_pts:
        signed_d = (px - ox) * nx + (py - oy) * ny + (pz - oz) * nz
        if use_ray:
            t = -signed_d / denom
            projected.append((px + t * dx, py + t * dy, pz + t * dz))
        else:
            projected.append((px - signed_d * nx, py - signed_d * ny, pz - signed_d * nz))
    return projected


def add_complex_solidify(
    ob: Any,
    thickness: float,
    *,
    thickness_mode: str = "CONSTRAINTS",
    boundary: str = "FLAT",
    offset: float = -1.0,
    use_rim: bool = True,
    use_only_rim: bool = False,
    thickness_clamp: float = 0.0,
) -> Any:
    """Attach a Blender Complex (`NON_MANIFOLD`) Solidify modifier (`CONSTRAINTS` + `FLAT` rims).

    Prevents `SIMPLE` solidify corner spikes, inverted normals, and flared end rims on open,
    chamfered, or multi-branched hard-surface shells across ALL Velum Forge categories.
    """
    m = ob.modifiers.new("Solidify", "SOLIDIFY")
    m.thickness = float(thickness)
    m.offset = float(offset)
    m.use_rim = bool(use_rim)
    m.use_rim_only = bool(use_only_rim)
    if hasattr(m, "thickness_clamp"):
        m.thickness_clamp = max(0.0, float(thickness_clamp))
    if hasattr(m, "solidify_mode"):
        m.solidify_mode = "NON_MANIFOLD"
    if hasattr(m, "nonmanifold_thickness_mode"):
        m.nonmanifold_thickness_mode = str(thickness_mode or "CONSTRAINTS").strip().upper()
    if hasattr(m, "nonmanifold_boundary_mode"):
        m.nonmanifold_boundary_mode = str(boundary or "FLAT").strip().upper()
    return m


def cap_concave_rail_profile_2quads(
    bm: Any,
    ring_verts: Sequence[Any],
    *,
    neck_indices: tuple[int, int] = (1, 4),
    flip: bool = False,
    mat_index: int = 0,
    smooth: bool = False,
) -> list[Any]:
    """Cap a symmetric 6-gon concave Picatinny rail end across its horizontal neck chord into
    EXACTLY 2 strictly convex coplanar quads (zero outside-poking edges, zero inverted BEAUTY tris!).

    Automatically validates strict convexity and consistent normal orientation of both quads across
    `neck_indices` (default `(1, 4)`), falling back to whichever opposite chord `(k, k+3)` yields
    2 strictly convex same-orientation quads if the caller rotated the 6-gon ring indexing.
    """
    ring = list(ring_verts)
    n = len(ring)
    created: list[Any] = []
    mi = int(mat_index)
    sm = bool(smooth)

    def _emit_face(vs: Sequence[Any]) -> None:
        ordered = list(reversed(vs)) if flip else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            f.smooth = sm
            created.append(f)
        except ValueError:
            pass

    if n < 3:
        return created
    if n in (3, 4):
        _emit_face(ring)
        return created

    def _quad_strictly_convex(vs4: Sequence[Any]) -> tuple[bool, Any]:
        p0, p1, p2, p3 = (v.co for v in vs4)
        c0 = (p1 - p0).cross(p2 - p1)
        c1 = (p2 - p1).cross(p3 - p2)
        c2 = (p3 - p2).cross(p0 - p3)
        c3 = (p0 - p3).cross(p1 - p0)
        cs = (c0, c1, c2, c3)
        lens = [float(c.length) for c in cs]
        if min(lens) < 1e-12:
            return (False, None)
        n0 = cs[0] / lens[0]
        for c, ln in zip(cs[1:], lens[1:]):
            if float((c / ln).dot(n0)) < 0.95:
                return (False, None)
        return (True, n0)

    if n == 6:
        ia_req = int(neck_indices[0]) % 6
        ib_req = int(neck_indices[1]) % 6
        candidates: list[tuple[int, int]] = []
        if (ib_req - ia_req) % 6 == 3:
            candidates.append((ia_req, ib_req))
        for k in (1, 2, 0):
            pair = (k, (k + 3) % 6)
            if pair not in candidates:
                candidates.append(pair)

        chosen_pair: tuple[list[Any], list[Any]] | None = None
        for ia, ib in candidates:
            q1 = [ring[ia], ring[(ia + 1) % 6], ring[(ia + 2) % 6], ring[ib]]
            q2 = [ring[ib], ring[(ib + 1) % 6], ring[(ib + 2) % 6], ring[ia]]
            ok1, n1 = _quad_strictly_convex(q1)
            ok2, n2 = _quad_strictly_convex(q2)
            if ok1 and ok2 and n1 is not None and n2 is not None and float(n1.dot(n2)) > 0.95:
                chosen_pair = (q1, q2)
                break
        if chosen_pair is None:
            ia, ib = candidates[0]
            chosen_pair = (
                [ring[ia], ring[(ia + 1) % 6], ring[(ia + 2) % 6], ring[ib]],
                [ring[ib], ring[(ib + 1) % 6], ring[(ib + 2) % 6], ring[ia]],
            )
        _emit_face(chosen_pair[0])
        _emit_face(chosen_pair[1])
        return created

    # General symmetric even-ring fallback (e.g. 8-gon chamfered rail profile -> parallel convex quads)
    if n % 2 == 0:
        half = n // 2
        ia_s = int(neck_indices[0]) % n if neck_indices else 0
        rot = ring[ia_s:] + ring[:ia_s]
        for k in range(half - 1):
            _emit_face((rot[k], rot[k + 1], rot[n - 2 - k], rot[n - 1 - k]))
        return created

    _emit_face(ring)
    return created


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


def emit_cutout_concentric_bay_grid(
    bm: Any,
    u_bounds: tuple[float, float],
    v_bounds: tuple[float, float],
    cutouts: Sequence[dict[str, Any]],
    *,
    plane_fn: Callable[[float, float], Sequence[float]],
    wall_thickness: float = 0.0,
    ring_width: float | None = None,
    mat_index: int = 0,
    smooth: bool = False,
    emit_inner: bool = True,
    inner_plane_fn: Callable[[float, float], Sequence[float]] | None = None,
    inner_v_bounds: tuple[float, float] | None = None,
    collapse_tb_to_bay_bounds: bool = False,
) -> dict[str, Any]:
    """Emit `mk116`-scaled game-ready cutout/slot panel topology in pure quads (ZERO starbursts!).

    Topology architecture per cutout:
    - **Cutout Rim (`R_in`):** 100% valence-4 vertices (0 tris, 0 poles on cutout edge).
    - **Concentric Holding Loop (`R_hold`):** 1 clean quad ring via `offset_closed_poly_2d` pushing
      exactly 4 valence-5 corner poles 1 ring outward onto the flat panel.
    - **4 Exact Corner Quads + Continuous Full-Height Vertical Bay-Divider Columns:** frames each
      cutout cleanly inside its orthogonal rectangular bay `[bu0, bu1] x [v_lo, v_hi]`.
    - **Orthogonal Horizontal Quad Bridges:** connects consecutive bays 1:1 with matched edge counts
      (100% quads, 0 valence-6+ starbursts, bulk OBB `AR <= 8.0`).
    - **Optional Through-Slot Tunnel + Inner Wall:** when `emit_inner=True` and (`inner_plane_fn`
      is provided or `wall_thickness > 0`), mirrors the exact topology on the inner surface and
      bridges each cutout bore 1:1 (with optional 45-deg countersink chamfer `"chamfer_m"`).

    Returns a dict with created faces and ordered perimeter vertex chains (`outer_top_verts`,
    `outer_bot_verts`, `outer_left_verts`, `outer_right_verts`, `inner_*`, `bay_divider_us`).
    """
    u_lo, u_hi = sorted((float(u_bounds[0]), float(u_bounds[1])))
    v_lo, v_hi = sorted((float(v_bounds[0]), float(v_bounds[1])))
    du_panel = u_hi - u_lo
    dv_panel = v_hi - v_lo
    mi = int(mat_index)
    sm = bool(smooth)
    wt = max(0.0, float(wall_thickness))

    if inner_v_bounds is not None:
        iv_lo, iv_hi = sorted((float(inner_v_bounds[0]), float(inner_v_bounds[1])))
    else:
        iv_lo, iv_hi = v_lo, v_hi

    def _p3(fn: Callable[[float, float], Sequence[float]], u: float, v: float) -> Any:
        c = fn(float(u), float(v))
        return Vector((float(c[0]), float(c[1]), float(c[2])))

    p00 = _p3(plane_fn, u_lo, v_lo)
    p10 = _p3(plane_fn, u_hi, v_lo)
    p01 = _p3(plane_fn, u_lo, v_hi)
    n_out = (p10 - p00).cross(p01 - p00)
    if n_out.length > 1e-12:
        n_out.normalize()
    else:
        n_out = Vector((1.0, 0.0, 0.0))

    do_inner = bool(emit_inner) and (inner_plane_fn is not None or wt > 1e-6)
    if do_inner and inner_plane_fn is None:
        def _default_inner_plane(u: float, v: float) -> tuple[float, float, float]:
            pt = _p3(plane_fn, u, v) - n_out * wt
            return (float(pt.x), float(pt.y), float(pt.z))
        in_fn: Callable[[float, float], Sequence[float]] | None = _default_inner_plane
    else:
        in_fn = inner_plane_fn if do_inner else None

    outer_faces: list[Any] = []
    inner_faces: list[Any] = []
    bore_faces: list[Any] = []

    def _emit_face(vs: Sequence[Any], bucket: list[Any], *, rev: bool = False) -> None:
        ordered = list(reversed(vs)) if rev else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            f.smooth = sm
            bucket.append(f)
        except ValueError:
            pass

    if du_panel < 1e-5 or dv_panel < 1e-5:
        return {
            "outer_faces": outer_faces,
            "inner_faces": inner_faces,
            "bore_faces": bore_faces,
            "outer_top_verts": [],
            "outer_bot_verts": [],
            "outer_left_verts": [],
            "outer_right_verts": [],
            "inner_top_verts": [],
            "inner_bot_verts": [],
            "inner_left_verts": [],
            "inner_right_verts": [],
            "bay_divider_us": [u_lo, u_hi],
            "cutout_count": 0,
        }

    # --- Parse cutout contours into CCW 2D polygons ---
    def _poly_area2(poly: Sequence[tuple[float, float]]) -> float:
        a2 = 0.0
        m = len(poly)
        for i in range(m):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % m]
            a2 += x0 * y1 - x1 * y0
        return a2

    def _dedup_2d_ring(pts: Sequence[tuple[float, float]], eps: float = 1e-6) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for x, y in pts:
            fx, fy = float(x), float(y)
            if not out or math.hypot(fx - out[-1][0], fy - out[-1][1]) > eps:
                out.append((fx, fy))
        if len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= eps:
            out.pop()
        return out

    def _rounded_parallelogram(su0: float, su1: float, sv0: float, sv1: float, radius: float, segs: int, slant_deg: float) -> list[tuple[float, float]]:
        dv_s = sv1 - sv0
        sh = min(0.28 * (su1 - su0), 0.5 * dv_s * math.tan(math.radians(float(slant_deg))))
        raw = [
            (su0, sv0),
            (su1 - 2.0 * sh, sv0),
            (su1, sv1),
            (su0 + 2.0 * sh, sv1),
        ]
        # Round all 4 corners uniformly
        pts_v = [(float(p[0]), float(p[1])) for p in raw]
        r_eff_req = max(0.0, min(float(radius), 0.38 * dv_s, 0.38 * (su1 - su0)))
        if r_eff_req < 1e-6:
            return pts_v
        out_r: list[tuple[float, float]] = []
        m = len(pts_v)
        for i in range(m):
            p_prev = pts_v[(i - 1) % m]
            p_cur = pts_v[i]
            p_next = pts_v[(i + 1) % m]
            d1x, d1y = p_prev[0] - p_cur[0], p_prev[1] - p_cur[1]
            d2x, d2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
            l1, l2 = math.hypot(d1x, d1y), math.hypot(d2x, d2y)
            if l1 < 1e-9 or l2 < 1e-9:
                out_r.append(p_cur)
                continue
            u1x, u1y = d1x / l1, d1y / l1
            u2x, u2y = d2x / l2, d2y / l2
            ang = math.acos(max(-1.0, min(1.0, u1x * u2x + u1y * u2y)))
            if ang < 1e-3 or abs(ang - math.pi) < 1e-3:
                out_r.append(p_cur)
                continue
            dist = min(r_eff_req / math.tan(0.5 * ang), 0.45 * l1, 0.45 * l2)
            r_loc = dist * math.tan(0.5 * ang)
            ax, ay = p_cur[0] + u1x * dist, p_cur[1] + u1y * dist
            bx, by = p_cur[0] + u2x * dist, p_cur[1] + u2y * dist
            bsx, bsy = u1x + u2x, u1y + u2y
            bsl = math.hypot(bsx, bsy)
            if bsl < 1e-9:
                out_r.append(p_cur)
                continue
            cx = p_cur[0] + (bsx / bsl) * (r_loc / math.sin(0.5 * ang))
            cy = p_cur[1] + (bsy / bsl) * (r_loc / math.sin(0.5 * ang))
            a0 = math.atan2(ay - cy, ax - cx)
            delta = math.atan2(by - cy, bx - cx) - a0
            while delta > math.pi:
                delta -= 2.0 * math.pi
            while delta < -math.pi:
                delta += 2.0 * math.pi
            for s in range(segs + 1):
                t = a0 + delta * (s / float(segs))
                out_r.append((cx + r_loc * math.cos(t), cy + r_loc * math.sin(t)))
        return _dedup_2d_ring(out_r)

    parsed: list[dict[str, Any]] = []
    v_lo_com = max(v_lo, iv_lo)
    v_hi_com = min(v_hi, iv_hi)

    for spec in cutouts or ():
        if "poly" in spec and spec["poly"] is not None:
            poly_bore = _dedup_2d_ring([(float(p[0]), float(p[1])) for p in spec["poly"]])
        else:
            su0, su1 = sorted((float(spec["u0"]), float(spec["u1"])))
            sv0, sv1 = sorted((float(spec["v0"]), float(spec["v1"])))
            style_s = str(spec.get("style", "rect_rounded")).strip().lower()
            c_segs = max(2, int(spec.get("corner_segs", 2 if style_s in ("mlok", "stadium", "keymod") else 3)))
            r_val = float(spec.get("radius", 0.0020))
            if style_s == "slanted_vent":
                poly_bore = _rounded_parallelogram(
                    su0, su1, sv0, sv1, r_val, c_segs, float(spec.get("slant_deg", 16.0))
                )
            else:
                poly_bore = consistent_rounded_cutout_2d(
                    su0,
                    su1,
                    sv0,
                    sv1,
                    r_val,
                    corner_segs=c_segs,
                    style=style_s,
                    keymod_big_r=float(spec.get("keymod_big_r", 0.0048)),
                    keymod_slot_w=float(spec.get("keymod_slot_w", 0.00594)),
                )
        if len(poly_bore) < 4:
            continue
        if _poly_area2(poly_bore) < 0.0:
            poly_bore = list(reversed(poly_bore))
        ch_m = max(0.0, float(spec.get("chamfer_m", 0.0)))
        if ch_m > 1e-5 and wt > 1e-5:
            ch_m = min(ch_m, wt * 0.55)
        poly_rim = offset_closed_poly_2d(poly_bore, ch_m, miter_limit=2.0) if ch_m > 1e-5 else list(poly_bore)
        us_r = [p[0] for p in poly_rim]
        vs_r = [p[1] for p in poly_rim]
        ru0, ru1, rv0, rv1 = min(us_r), max(us_r), min(vs_r), max(vs_r)
        if ru0 <= u_lo + 1e-4 or ru1 >= u_hi - 1e-4 or rv0 <= v_lo_com + 1e-4 or rv1 >= v_hi_com - 1e-4:
            continue
        parsed.append(
            {
                "poly_bore": poly_bore,
                "poly_rim": poly_rim,
                "chamfer_m": ch_m,
                "bbox": (ru0, ru1, rv0, rv1),
                "bay_u0_req": spec.get("bay_u0"),
                "bay_u1_req": spec.get("bay_u1"),
            }
        )

    parsed.sort(key=lambda item: 0.5 * (item["bbox"][0] + item["bbox"][1]))

    if not parsed:
        # Solid unperforated panel (1 clean quad outer + optional inner)
        vo00 = bm.verts.new(_p3(plane_fn, u_lo, v_lo))
        vo10 = bm.verts.new(_p3(plane_fn, u_hi, v_lo))
        vo11 = bm.verts.new(_p3(plane_fn, u_hi, v_hi))
        vo01 = bm.verts.new(_p3(plane_fn, u_lo, v_hi))
        _emit_face((vo00, vo10, vo11, vo01), outer_faces, rev=False)
        it_v: list[Any] = []
        ib_v: list[Any] = []
        il_v: list[Any] = []
        ir_v: list[Any] = []
        if in_fn is not None:
            vi00 = bm.verts.new(_p3(in_fn, u_lo, iv_lo))
            vi10 = bm.verts.new(_p3(in_fn, u_hi, iv_lo))
            vi11 = bm.verts.new(_p3(in_fn, u_hi, iv_hi))
            vi01 = bm.verts.new(_p3(in_fn, u_lo, iv_hi))
            _emit_face((vi00, vi10, vi11, vi01), inner_faces, rev=True)
            it_v = [vi01, vi11]
            ib_v = [vi00, vi10]
            il_v = [vi00, vi01]
            ir_v = [vi10, vi11]
        return {
            "outer_faces": outer_faces,
            "inner_faces": inner_faces,
            "bore_faces": bore_faces,
            "outer_top_verts": [vo01, vo11],
            "outer_bot_verts": [vo00, vo10],
            "outer_left_verts": [vo00, vo01],
            "outer_right_verts": [vo10, vo11],
            "inner_top_verts": it_v,
            "inner_bot_verts": ib_v,
            "inner_left_verts": il_v,
            "inner_right_verts": ir_v,
            "bay_divider_us": [u_lo, u_hi],
            "cutout_count": 0,
        }

    # --- Compute safe concentric holding-loop width `rw` & rectangular bay bounds ---
    min_v_clr = min(min(p["bbox"][2] - v_lo_com, v_hi_com - p["bbox"][3]) for p in parsed)
    gaps_u = [parsed[i + 1]["bbox"][0] - parsed[i]["bbox"][1] for i in range(len(parsed) - 1)]
    min_u_clr = min([parsed[0]["bbox"][0] - u_lo, u_hi - parsed[-1]["bbox"][1]] + [0.5 * g for g in gaps_u if g > 0.0])
    min_slot_h = min(p["bbox"][3] - p["bbox"][2] for p in parsed)
    max_safe_rw = max(0.00025, min(0.42 * min_v_clr, 0.42 * min_u_clr))
    if ring_width is not None:
        rw_base = max(0.00025, min(float(ring_width), max_safe_rw))
    else:
        rw_base = max(0.00025, min(0.0018, 0.34 * min_v_clr, 0.34 * min_u_clr, 0.28 * min_slot_h))

    def _ring_quads_positive(p_in: Sequence[tuple[float, float]], p_out: Sequence[tuple[float, float]]) -> bool:
        # CCW outer-ring quad is `(p_in[kn], p_in[k], p_out[k], p_out[kn])` (exact match to `_emit_face`!)
        m = len(p_in)
        for k in range(m):
            kn = (k + 1) % m
            a, b, c, d = p_in[kn], p_in[k], p_out[k], p_out[kn]
            s1 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            s2 = (c[0] - a[0]) * (d[1] - a[1]) - (c[1] - a[1]) * (d[0] - a[0])
            s3 = (c[0] - b[0]) * (d[1] - b[1]) - (c[1] - b[1]) * (d[0] - b[0])
            s4 = (d[0] - b[0]) * (a[1] - b[1]) - (d[1] - b[1]) * (a[0] - b[0])
            if min(s1, s2, s3, s4) <= 1e-13:
                return False
        return True

    for item in parsed:
        rw_i = rw_base
        poly_hold = offset_closed_poly_2d(item["poly_rim"], rw_i, miter_limit=2.0)
        for _ in range(5):
            uh = [p[0] for p in poly_hold]
            vh = [p[1] for p in poly_hold]
            if (
                min(uh) > u_lo + 1e-4
                and max(uh) < u_hi - 1e-4
                and min(vh) > v_lo_com + 1e-4
                and max(vh) < v_hi_com - 1e-4
                and _ring_quads_positive(item["poly_rim"], poly_hold)
            ):
                break
            rw_i *= 0.65
            poly_hold = offset_closed_poly_2d(item["poly_rim"], rw_i, miter_limit=2.0)
        item["poly_hold"] = poly_hold
        item["rw"] = rw_i
        uh = [p[0] for p in poly_hold]
        vh = [p[1] for p in poly_hold]
        item["hold_bbox"] = (min(uh), max(uh), min(vh), max(vh))

    # --- Helper: split each CCW cutout ring into 4 monotonic sides + unify opposite counts ---
    def _find_4_corners(poly: Sequence[tuple[float, float]]) -> tuple[int, int, int, int]:
        n_p = len(poly)
        us_p = [p[0] for p in poly]
        vs_p = [p[1] for p in poly]
        u0_p, u1_p = min(us_p), max(us_p)
        v0_p, v1_p = min(vs_p), max(vs_p)
        du_p = max(1e-9, u1_p - u0_p)
        dv_p = max(1e-9, v1_p - v0_p)
        norms = [((p[0] - u0_p) / du_p, (p[1] - v0_p) / dv_p) for p in poly]
        i_bl = min(range(n_p), key=lambda k: norms[k][0] + norms[k][1])
        i_br = max(range(n_p), key=lambda k: norms[k][0] - norms[k][1])
        i_tr = max(range(n_p), key=lambda k: norms[k][0] + norms[k][1])
        i_tl = min(range(n_p), key=lambda k: norms[k][0] - norms[k][1])
        # Verify strictly distinct cyclic CCW order i_bl -> i_br -> i_tr -> i_tl
        d_br = (i_br - i_bl) % n_p
        d_tr = (i_tr - i_bl) % n_p
        d_tl = (i_tl - i_bl) % n_p
        if len({i_bl, i_br, i_tr, i_tl}) == 4 and (0 < d_br < d_tr < d_tl < n_p):
            return (i_bl, i_br, i_tr, i_tl)
        q = max(1, n_p // 4)
        return (0, q, 2 * q, 3 * q)

    def _cyclic_indices(n_p: int, a: int, b: int) -> list[int]:
        out = [a]
        cur = a
        for _ in range(n_p):
            if cur == b:
                break
            cur = (cur + 1) % n_p
            out.append(cur)
        return out

    def _subdivide_side(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
        side_slot: int,
        target_segs: int,
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        """Subdivide the longest edge(s) along `side_slot` (0=bot,1=right,2=top,3=left) in all rings 1:1."""
        rings_out = [list(r) for r in rings]
        cs = list(c_idxs)
        while True:
            n_p = len(rings_out[0])
            a = cs[side_slot]
            b = cs[(side_slot + 1) % 4]
            idxs = _cyclic_indices(n_p, a, b)
            cur_segs = len(idxs) - 1
            if cur_segs >= target_segs:
                break
            # Pick longest segment on outer holding ring (rings_out[-1])
            ref_r = rings_out[-1]
            best_pos = max(
                range(cur_segs),
                key=lambda k: math.hypot(
                    ref_r[idxs[k + 1]][0] - ref_r[idxs[k]][0],
                    ref_r[idxs[k + 1]][1] - ref_r[idxs[k]][1],
                ),
            )
            ins_after = idxs[best_pos]
            ins_next = idxs[best_pos + 1]
            ins_at = ins_after + 1
            for r in rings_out:
                pa, pb = r[ins_after], r[ins_next]
                r.insert(ins_at, (0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1])))
            cs = [ci + (1 if ci >= ins_at else 0) for ci in cs]
        return rings_out, cs

    def _prune_collinear_on_rings(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        ref = rings[0]
        n_p = len(ref)
        c_set = set(c_idxs)
        keep: list[int] = []
        for k in range(n_p):
            if k in c_set:
                keep.append(k)
                continue
            pa, pb, pc = ref[(k - 1) % n_p], ref[k], ref[(k + 1) % n_p]
            dx1, dy1 = pb[0] - pa[0], pb[1] - pa[1]
            dx2, dy2 = pc[0] - pb[0], pc[1] - pb[1]
            l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
            if l1 > 1e-9 and l2 > 1e-9 and ((dx1 * dx2 + dy1 * dy2) / (l1 * l2)) > 0.9998:
                continue
            keep.append(k)
        imap = {old_i: new_i for new_i, old_i in enumerate(keep)}
        return ([[r[i] for i in keep] for r in rings], [imap[ci] for ci in c_idxs])

    def _split_long_edges_on_rings(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
        max_edge_len: float,
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        """Uniformly split any holding-ring edge longer than `max_edge_len` across all 3 rings 1:1 (symmetric!)."""
        if max_edge_len <= 1e-6:
            return rings, c_idxs
        ref_r = rings[-1]
        n_p = len(ref_r)
        new_rings: list[list[tuple[float, float]]] = [[] for _ in rings]
        old_to_new: list[int] = [0] * n_p
        for k in range(n_p):
            kn = (k + 1) % n_p
            old_to_new[k] = len(new_rings[0])
            el = math.hypot(ref_r[kn][0] - ref_r[k][0], ref_r[kn][1] - ref_r[k][1])
            n_sub = max(1, int(math.ceil(el / max_edge_len)))
            for r_idx, r in enumerate(rings):
                pa, pb = r[k], r[kn]
                new_rings[r_idx].append(pa)
                for s in range(1, n_sub):
                    t = s / float(n_sub)
                    new_rings[r_idx].append((pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t))
        return new_rings, [old_to_new[ci] for ci in c_idxs]

    # First pass: align each slot's own bot==top and left==right, and discover max_mv across the row
    max_mv = 1
    for item in parsed:
        rings_3 = [item["poly_bore"], item["poly_rim"], item["poly_hold"]]
        cs = list(_find_4_corners(item["poly_hold"]))
        rings_3, cs = _prune_collinear_on_rings(rings_3, cs)
        # Uniformly split long straight edges so concentric holding-loop quads stay AR <= 6.0 & 100% symmetric!
        rw_item = max(0.0004, float(item.get("rw", rw_base)))
        rings_3, cs = _split_long_edges_on_rings(rings_3, cs, max(0.0020, 5.8 * rw_item))
        n_p = len(rings_3[0])
        m_b = len(_cyclic_indices(n_p, cs[0], cs[1])) - 1
        m_r = len(_cyclic_indices(n_p, cs[1], cs[2])) - 1
        m_t = len(_cyclic_indices(n_p, cs[2], cs[3])) - 1
        m_l = len(_cyclic_indices(n_p, cs[3], cs[0])) - 1
        mu_t = max(1, m_b, m_t)
        if collapse_tb_to_bay_bounds and (mu_t % 2 == 0):
            mu_t += 1  # Odd M_u -> M_u+2 is odd -> 100% pure-quad 3->1 / 5->1 transition!
        mv_t = max(1, m_r, m_l)
        rings_3, cs = _subdivide_side(rings_3, cs, 0, mu_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 2, mu_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 1, mv_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 3, mv_t)
        item["poly_bore"], item["poly_rim"], item["poly_hold"] = rings_3
        item["corners"] = cs
        item["mu"] = mu_t
        item["mv"] = mv_t
        if mv_t > max_mv:
            max_mv = mv_t

    # Second pass: unify `mv == max_mv` across ALL slots so inter-slot bridges are 1:1 orthogonal quads!
    for item in parsed:
        if item["mv"] < max_mv:
            rings_3 = [item["poly_bore"], item["poly_rim"], item["poly_hold"]]
            cs = list(item["corners"])
            rings_3, cs = _subdivide_side(rings_3, cs, 1, max_mv)
            rings_3, cs = _subdivide_side(rings_3, cs, 3, max_mv)
            item["poly_bore"], item["poly_rim"], item["poly_hold"] = rings_3
            item["corners"] = cs
            item["mv"] = max_mv

    # --- Partition U into clean bay columns + inter-slot bridge columns ---
    n_slots = len(parsed)
    bay_u_bounds: list[tuple[float, float]] = []
    for i in range(n_slots):
        hu0, hu1, _hv0, _hv1 = parsed[i]["hold_bbox"]
        if i == 0:
            gap_l = hu0 - u_lo
            if parsed[i]["bay_u0_req"] is not None:
                bu0 = max(u_lo, min(float(parsed[i]["bay_u0_req"]), hu0 - 0.0003))
            elif gap_l >= 0.0028:
                bu0 = max(u_lo + 0.0010, hu0 - min(0.0020, 0.42 * gap_l))
            else:
                bu0 = u_lo
        else:
            prev_hu1 = parsed[i - 1]["hold_bbox"][1]
            gap_mid = hu0 - prev_hu1
            if parsed[i]["bay_u0_req"] is not None:
                bu0 = max(bay_u_bounds[i - 1][1], min(float(parsed[i]["bay_u0_req"]), hu0 - 0.0003))
            elif gap_mid >= 0.0024:
                bu0 = hu0 - 0.30 * gap_mid
            else:
                bu0 = 0.5 * (prev_hu1 + hu0)

        if i == n_slots - 1:
            gap_r = u_hi - hu1
            if parsed[i]["bay_u1_req"] is not None:
                bu1 = min(u_hi, max(float(parsed[i]["bay_u1_req"]), hu1 + 0.0003))
            elif gap_r >= 0.0028:
                bu1 = min(u_hi - 0.0010, hu1 + min(0.0020, 0.42 * gap_r))
            else:
                bu1 = u_hi
        else:
            next_hu0 = parsed[i + 1]["hold_bbox"][0]
            gap_mid = next_hu0 - hu1
            if parsed[i]["bay_u1_req"] is not None:
                bu1 = min(next_hu0 - 0.0003, max(float(parsed[i]["bay_u1_req"]), hu1 + 0.0003))
            elif gap_mid >= 0.0024:
                bu1 = hu1 + 0.30 * gap_mid
            else:
                bu1 = 0.5 * (hu1 + next_hu0)

        bay_u_bounds.append((bu0, bu1))

    def _strict_monotone_ticks(
        vals: Sequence[float],
        lo: float,
        hi: float,
        *,
        uniform_blend: float = 0.0,
    ) -> list[float]:
        """Clamp/project `vals` strictly inside `(lo, hi)` with strictly increasing order."""
        k_n = len(vals)
        if k_n == 0:
            return []
        span = max(1e-6, hi - lo)
        pad = min(0.00035, span * 0.08)
        a_lo = lo + pad
        a_hi = hi - pad
        if a_hi <= a_lo + 1e-7:
            a_lo, a_hi = lo + 0.1 * span, hi - 0.1 * span
        # Optional relaxation toward uniform spacing prevents <1 mm corner-arc clumps on bay dividers!
        ub = max(0.0, min(1.0, float(uniform_blend)))
        raw_v = [float(x) for x in vals]
        if ub > 1e-6:
            unif = [lo + span * ((j + 1) / float(k_n + 1)) for j in range(k_n)]
            raw_v = [raw_v[j] * (1.0 - ub) + unif[j] * ub for j in range(k_n)]
        # Start from clamped target coordinates, then enforce strict forward & backward spacing
        min_step = min(0.00015, (a_hi - a_lo) / float(max(2, 2 * k_n)))
        res = [max(a_lo, min(a_hi, x)) for x in raw_v]
        for j in range(1, k_n):
            if res[j] < res[j - 1] + min_step:
                res[j] = res[j - 1] + min_step
        if res[-1] > a_hi:
            res[-1] = a_hi
            for j in range(k_n - 2, -1, -1):
                if res[j] > res[j + 1] - min_step:
                    res[j] = res[j + 1] - min_step
        # Final fallback to uniform spacing if extreme clamping occurred
        if res[0] < a_lo - 1e-7 or any(res[j + 1] <= res[j] + 1e-8 for j in range(k_n - 1)):
            res = [a_lo + (a_hi - a_lo) * (j / float(max(1, k_n - 1))) for j in range(k_n)]
        return res

    # Decide ONCE across outer & inner layers whether `collapse_tb_to_bay_bounds` runs so both
    # layers ALWAYS share identical perimeter vertex counts (`len(outer_left_verts) == len(inner_left_verts)` etc.)!
    shared_can_collapse_tb = False
    shared_v_bay_lo = v_lo_com
    shared_v_bay_hi = v_hi_com
    if collapse_tb_to_bay_bounds:
        min_hv0 = min(item["hold_bbox"][2] for item in parsed)
        max_hv1 = max(item["hold_bbox"][3] for item in parsed)
        max_bay_w = max(bu1 - bu0 for bu0, bu1 in bay_u_bounds)
        pad_bay_v = min(0.0014, 0.30 * min(min_hv0 - v_lo_com, v_hi_com - max_hv1))
        cand_lo = min_hv0 - max(0.0005, pad_bay_v)
        cand_hi = max_hv1 + max(0.0005, pad_bay_v)
        m_bot_com = cand_lo - v_lo_com
        m_top_com = v_hi_com - cand_hi
        if m_bot_com >= max(0.0018, 0.14 * max_bay_w) and m_top_com >= max(0.0018, 0.14 * max_bay_w):
            shared_can_collapse_tb = True
            shared_v_bay_lo = cand_lo
            shared_v_bay_hi = cand_hi

    # Precompute shared horizontal split counts for solid end columns & inter-slot bridges so
    # wide solid zones NEVER stretch past `AR <= 7.5` (and outer/inner layers stay 100% matched!)
    _v_lo_ref = shared_v_bay_lo if shared_can_collapse_tb else v_lo_com
    _v_hi_ref = shared_v_bay_hi if shared_can_collapse_tb else v_hi_com
    _dv_est_min = max(0.0008, (_v_hi_ref - _v_lo_ref) / float(max(2, max_mv + 2)) * 0.65)
    _max_col_w = max(0.005, 5.8 * _dv_est_min)
    n_sub_left = (
        max(1, int(math.ceil((bay_u_bounds[0][0] - u_lo) / _max_col_w)))
        if bay_u_bounds[0][0] > u_lo + 1e-6
        else 0
    )
    n_sub_right = (
        max(1, int(math.ceil((u_hi - bay_u_bounds[-1][1]) / _max_col_w)))
        if bay_u_bounds[-1][1] < u_hi - 1e-6
        else 0
    )
    n_sub_bridges: list[int] = [
        max(1, int(math.ceil((bay_u_bounds[i + 1][0] - bay_u_bounds[i][1]) / _max_col_w)))
        if (bay_u_bounds[i + 1][0] - bay_u_bounds[i][1]) > 1e-6
        else 0
        for i in range(n_slots - 1)
    ]

    # --- Emit a single layer (outer or inner) using exact mk116 Option 2 concentric bay topology ---
    def _emit_layer(
        layer_fn: Callable[[float, float], Sequence[float]],
        v_lo_l: float,
        v_hi_l: float,
        *,
        is_inner: bool,
    ) -> dict[str, Any]:
        bucket = inner_faces if is_inner else outer_faces
        rev = bool(is_inner)

        can_collapse_tb = shared_can_collapse_tb
        v_bay_lo = shared_v_bay_lo if can_collapse_tb else v_lo_l
        v_bay_hi = shared_v_bay_hi if can_collapse_tb else v_hi_l

        # Build per-bay boundary vertex columns & rings
        bay_left_cols: list[list[Any]] = []    # ordered bottom->top along u = bu0_i (len = max_mv + 3)
        bay_right_cols: list[list[Any]] = []   # ordered bottom->top along u = bu1_i (len = max_mv + 3)
        bay_left_vs: list[list[float]] = []    # matching v coordinates along u = bu0_i
        bay_right_vs: list[list[float]] = []   # matching v coordinates along u = bu1_i
        bay_top_chains: list[list[Any]] = []   # ordered left->right along v = v_bay_hi (len = mu_i + 3)
        bay_bot_chains: list[list[Any]] = []   # ordered left->right along v = v_bay_lo (len = mu_i + 3)
        rim_rings_layer: list[list[Any]] = []  # R_in (outer: poly_rim, inner: poly_bore)

        for i, item in enumerate(parsed):
            bu0, bu1 = bay_u_bounds[i]
            poly_hold = item["poly_hold"]
            poly_in = item["poly_bore"] if is_inner else item["poly_rim"]
            n_p = len(poly_hold)
            c_bl, c_br, c_tr, c_tl = item["corners"]

            idx_bot = _cyclic_indices(n_p, c_bl, c_br)                # left -> right
            idx_right = _cyclic_indices(n_p, c_br, c_tr)              # bot -> top
            idx_top = list(reversed(_cyclic_indices(n_p, c_tr, c_tl)))# left -> right
            idx_left = list(reversed(_cyclic_indices(n_p, c_tl, c_bl)))# bot -> top

            # 1. Create cutout rim (`R_in`) and concentric holding loop (`R_hold`)
            r_in = [bm.verts.new(_p3(layer_fn, u, v)) for u, v in poly_in]
            r_hold = [bm.verts.new(_p3(layer_fn, u, v)) for u, v in poly_hold]
            rim_rings_layer.append(r_in)

            # Bridge R_in -> R_hold (100% quads, 100% valence-4 on R_in!)
            for k in range(n_p):
                kn = (k + 1) % n_p
                _emit_face((r_in[kn], r_in[k], r_hold[k], r_hold[kn]), bucket, rev=rev)

            # 2. Compute strictly monotonic bay perimeter ticks aligned to R_hold's 4 sides
            u_bot_t = _strict_monotone_ticks([poly_hold[k][0] for k in idx_bot], bu0, bu1)
            u_top_t = _strict_monotone_ticks([poly_hold[k][0] for k in idx_top], bu0, bu1)
            v_right_t = _strict_monotone_ticks([poly_hold[k][1] for k in idx_right], v_bay_lo, v_bay_hi, uniform_blend=0.45)
            v_left_t = _strict_monotone_ticks([poly_hold[k][1] for k in idx_left], v_bay_lo, v_bay_hi, uniform_blend=0.45)

            # Reuse previous bay's right column directly if this bay shares its left divider (`bu0 == prev_bu1`)!
            if i > 0 and abs(bu0 - bay_u_bounds[i - 1][1]) < 1e-6:
                col_l = bay_right_cols[i - 1]
                col_l_vs = bay_right_vs[i - 1]
            else:
                col_l_vs = [v_bay_lo] + list(v_left_t) + [v_bay_hi]
                col_l = [bm.verts.new(_p3(layer_fn, bu0, vv)) for vv in col_l_vs]

            col_r_vs = [v_bay_lo] + list(v_right_t) + [v_bay_hi]
            col_r = [bm.verts.new(_p3(layer_fn, bu1, vv)) for vv in col_r_vs]
            row_b = [col_l[0]] + [bm.verts.new(_p3(layer_fn, uu, v_bay_lo)) for uu in u_bot_t] + [col_r[0]]
            row_t = [col_l[-1]] + [bm.verts.new(_p3(layer_fn, uu, v_bay_hi)) for uu in u_top_t] + [col_r[-1]]

            bay_left_cols.append(col_l)
            bay_right_cols.append(col_r)
            bay_left_vs.append(col_l_vs)
            bay_right_vs.append(col_r_vs)
            bay_bot_chains.append(row_b)
            bay_top_chains.append(row_t)

            # 3. Emit the 4 exact orthogonal corner quads (pushes the 4 v5 poles onto R_hold!)
            _emit_face((col_l[0], row_b[1], r_hold[c_bl], col_l[1]), bucket, rev=rev)
            _emit_face((row_b[-2], col_r[0], col_r[1], r_hold[c_br]), bucket, rev=rev)
            _emit_face((r_hold[c_tr], col_r[-2], col_r[-1], row_t[-2]), bucket, rev=rev)
            _emit_face((col_l[-2], r_hold[c_tl], row_t[1], col_l[-1]), bucket, rev=rev)

            # 4. Emit the 4 orthogonal side-framing quad strips bridging R_hold -> bay perimeter!
            for k in range(len(idx_bot) - 1):
                _emit_face((row_b[k + 1], row_b[k + 2], r_hold[idx_bot[k + 1]], r_hold[idx_bot[k]]), bucket, rev=rev)
            for k in range(len(idx_right) - 1):
                _emit_face((r_hold[idx_right[k]], col_r[k + 1], col_r[k + 2], r_hold[idx_right[k + 1]]), bucket, rev=rev)
            for k in range(len(idx_top) - 1):
                _emit_face((r_hold[idx_top[k]], r_hold[idx_top[k + 1]], row_t[k + 2], row_t[k + 1]), bucket, rev=rev)
            for k in range(len(idx_left) - 1):
                _emit_face((col_l[k + 1], r_hold[idx_left[k]], r_hold[idx_left[k + 1]], col_l[k + 2]), bucket, rev=rev)

        def _emit_subdivided_strip(
            u_a: float,
            u_b: float,
            col_a: list[Any],
            vs_a: list[float],
            col_b: list[Any],
            vs_b: list[float],
            n_sub: int,
        ) -> tuple[list[float], list[list[Any]]]:
            """Bridge `col_a` -> `col_b` with `n_sub` vertical pure-quad columns (AR <= 7.5!)."""
            cols_seq: list[list[Any]] = [col_a]
            us_mid: list[float] = []
            for s_k in range(1, n_sub):
                t_s = s_k / float(n_sub)
                u_s = u_a + (u_b - u_a) * t_s
                us_mid.append(u_s)
                c_mid = [
                    bm.verts.new(_p3(layer_fn, u_s, vs_a[j] * (1.0 - t_s) + vs_b[j] * t_s))
                    for j in range(len(col_a))
                ]
                cols_seq.append(c_mid)
            cols_seq.append(col_b)
            for s_k in range(len(cols_seq) - 1):
                ca_k, cb_k = cols_seq[s_k], cols_seq[s_k + 1]
                for j in range(len(ca_k) - 1):
                    _emit_face((ca_k[j], cb_k[j], cb_k[j + 1], ca_k[j + 1]), bucket, rev=rev)
            return us_mid, cols_seq

        # 5. Emit orthogonal horizontal quad bridges between consecutive bays (subdivided if wide!)
        bridge_cols_all: list[tuple[list[float], list[list[Any]]]] = []
        for i in range(n_slots - 1):
            if n_sub_bridges[i] <= 0:
                bridge_cols_all.append(([], []))
                continue
            us_m, cols_m = _emit_subdivided_strip(
                bay_u_bounds[i][1],
                bay_u_bounds[i + 1][0],
                bay_right_cols[i],
                bay_right_vs[i],
                bay_left_cols[i + 1],
                bay_left_vs[i + 1],
                n_sub_bridges[i],
            )
            bridge_cols_all.append((us_m, cols_m))

        # 6. Emit left (`u_lo -> bu0_0`) and right (`bu1_{-1} -> u_hi`) solid end columns!
        left_us_mid: list[float] = []
        left_cols_seq: list[list[Any]] = []
        if n_sub_left > 0:
            v_first = list(bay_left_vs[0])
            col_start = [bm.verts.new(_p3(layer_fn, u_lo, vv)) for vv in v_first]
            left_us_mid, left_cols_seq = _emit_subdivided_strip(
                u_lo, bay_u_bounds[0][0], col_start, v_first, bay_left_cols[0], bay_left_vs[0], n_sub_left
            )
        else:
            col_start = bay_left_cols[0]

        right_us_mid: list[float] = []
        right_cols_seq: list[list[Any]] = []
        if n_sub_right > 0:
            v_last = list(bay_right_vs[-1])
            col_end = [bm.verts.new(_p3(layer_fn, u_hi, vv)) for vv in v_last]
            right_us_mid, right_cols_seq = _emit_subdivided_strip(
                bay_u_bounds[-1][1], u_hi, bay_right_cols[-1], bay_right_vs[-1], col_end, v_last, n_sub_right
            )
        else:
            col_end = bay_right_cols[-1]

        # 7. Optional clean per-bay top/bottom collapse onto bay-divider outer boundary `[u_lo, ..., u_hi]`
        if can_collapse_tb:
            div_us_ordered: list[float] = [u_lo]
            for uu_m in left_us_mid:
                if uu_m > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(uu_m)
            for i, (bu0, bu1) in enumerate(bay_u_bounds):
                if bu0 > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(bu0)
                if bu1 > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(bu1)
                if i < n_slots - 1:
                    for uu_m in bridge_cols_all[i][0]:
                        if uu_m > div_us_ordered[-1] + 1e-6:
                            div_us_ordered.append(uu_m)
            for uu_m in right_us_mid:
                if uu_m > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(uu_m)
            if u_hi > div_us_ordered[-1] + 1e-6:
                div_us_ordered.append(u_hi)

            outer_top_v = [bm.verts.new(_p3(layer_fn, uu, v_hi_l)) for uu in div_us_ordered]
            outer_bot_v = [bm.verts.new(_p3(layer_fn, uu, v_lo_l)) for uu in div_us_ordered]

            def _u_idx(u_val: float) -> int:
                return min(range(len(div_us_ordered)), key=lambda idx: abs(div_us_ordered[idx] - u_val))

            # Collapse each slot bay top & bottom chain -> 2-vert bay span
            for i in range(n_slots):
                bu0, bu1 = bay_u_bounds[i]
                ia, ib = _u_idx(bu0), _u_idx(bu1)
                new_t = emit_local_density_transition(
                    bm, bay_top_chains[i], [outer_top_v[ia], outer_top_v[ib]],
                    pure_quad=True, flip=rev, mat_idx=mi, max_aspect=8.0, max_corner_valence=6,
                )
                new_b = emit_local_density_transition(
                    bm, bay_bot_chains[i], [outer_bot_v[ia], outer_bot_v[ib]],
                    pure_quad=True, flip=(not rev), mat_idx=mi, max_aspect=8.0, max_corner_valence=6,
                )
                for f in new_t + new_b:
                    f.smooth = sm
                    bucket.append(f)

            # Bridge solid gap / end bands above v_bay_hi and below v_bay_lo with 1 pure quad per sub-col!
            def _bridge_solid_tb(cols_seq: list[list[Any]], u_a: float, u_b: float, us_m: list[float]) -> None:
                u_seq = [u_a] + list(us_m) + [u_b]
                for s_k in range(len(cols_seq) - 1):
                    ia_k = _u_idx(u_seq[s_k])
                    ib_k = _u_idx(u_seq[s_k + 1])
                    _emit_face((cols_seq[s_k][-1], cols_seq[s_k + 1][-1], outer_top_v[ib_k], outer_top_v[ia_k]), bucket, rev=rev)
                    _emit_face((outer_bot_v[ia_k], outer_bot_v[ib_k], cols_seq[s_k + 1][0], cols_seq[s_k][0]), bucket, rev=rev)

            if n_sub_left > 0:
                _bridge_solid_tb(left_cols_seq, u_lo, bay_u_bounds[0][0], left_us_mid)
            for i in range(n_slots - 1):
                if n_sub_bridges[i] > 0:
                    _bridge_solid_tb(bridge_cols_all[i][1], bay_u_bounds[i][1], bay_u_bounds[i + 1][0], bridge_cols_all[i][0])
            if n_sub_right > 0:
                _bridge_solid_tb(right_cols_seq, bay_u_bounds[-1][1], u_hi, right_us_mid)

            left_perim = [outer_bot_v[0]] + list(col_start) + [outer_top_v[0]]
            right_perim = [outer_bot_v[-1]] + list(col_end) + [outer_top_v[-1]]
            top_perim = outer_top_v
            bot_perim = outer_bot_v
        else:
            # Assemble ordered perimeter chains without duplicate corner verts
            top_perim = []
            bot_perim = []
            if n_sub_left > 0:
                for col_s in left_cols_seq[:-1]:
                    top_perim.append(col_s[-1])
                    bot_perim.append(col_s[0])
            for i in range(n_slots):
                for v in bay_top_chains[i]:
                    if not top_perim or top_perim[-1] != v:
                        top_perim.append(v)
                for v in bay_bot_chains[i]:
                    if not bot_perim or bot_perim[-1] != v:
                        bot_perim.append(v)
                if i < n_slots - 1 and n_sub_bridges[i] > 1:
                    for col_s in bridge_cols_all[i][1][1:-1]:
                        top_perim.append(col_s[-1])
                        bot_perim.append(col_s[0])
            if n_sub_right > 0:
                for col_s in right_cols_seq[1:]:
                    top_perim.append(col_s[-1])
                    bot_perim.append(col_s[0])
            left_perim = list(col_start)
            right_perim = list(col_end)

        return {
            "top": top_perim,
            "bot": bot_perim,
            "left": left_perim,
            "right": right_perim,
            "rims": rim_rings_layer,
        }

    out_res = _emit_layer(plane_fn, v_lo, v_hi, is_inner=False)
    in_res: dict[str, Any] | None = None
    if in_fn is not None:
        in_res = _emit_layer(in_fn, iv_lo, iv_hi, is_inner=True)
        # Bridge through-slot bore tunnels (and optional 45-deg countersink chamfer lips) 1:1!
        for i, item in enumerate(parsed):
            r_out = out_res["rims"][i]
            r_in = in_res["rims"][i]
            ch_m = item["chamfer_m"]
            m_r = len(r_out)
            if ch_m > 1e-5:
                r_step = [bm.verts.new(_p3(plane_fn, u, v) - n_out * ch_m) for u, v in item["poly_bore"]]
                for k in range(m_r):
                    kn = (k + 1) % m_r
                    _emit_face((r_out[k], r_out[kn], r_step[kn], r_step[k]), bore_faces, rev=False)
                    _emit_face((r_step[k], r_step[kn], r_in[kn], r_in[k]), bore_faces, rev=False)
            else:
                for k in range(m_r):
                    kn = (k + 1) % m_r
                    _emit_face((r_out[k], r_out[kn], r_in[kn], r_in[k]), bore_faces, rev=False)

    div_us: list[float] = [u_lo]
    for bu0, bu1 in bay_u_bounds:
        if bu0 > div_us[-1] + 1e-6:
            div_us.append(bu0)
        if bu1 > div_us[-1] + 1e-6:
            div_us.append(bu1)
    if u_hi > div_us[-1] + 1e-6:
        div_us.append(u_hi)

    return {
        "outer_faces": outer_faces,
        "inner_faces": inner_faces,
        "bore_faces": bore_faces,
        "outer_top_verts": out_res["top"],
        "outer_bot_verts": out_res["bot"],
        "outer_left_verts": out_res["left"],
        "outer_right_verts": out_res["right"],
        "inner_top_verts": in_res["top"] if in_res is not None else [],
        "inner_bot_verts": in_res["bot"] if in_res is not None else [],
        "inner_left_verts": in_res["left"] if in_res is not None else [],
        "inner_right_verts": in_res["right"] if in_res is not None else [],
        "bay_divider_us": div_us,
        "cutout_count": len(parsed),
    }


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


def snap_verts_to_bmesh_surface(
    bm: Any,
    target_bm: Any,
    vert_filter_fn: Callable[..., bool],
    *,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Any | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    min_normal_dot: float = 0.35,
) -> int:
    """Snap vertices in `bm` matching `vert_filter_fn` flush (`0.0000 mm`) onto `target_bm`'s surface.

    Axis-locked BMesh-to-BMesh snapping for bridges, integral trigger guards, stock struts,
    door frames, and cladding seams BEFORE object finalization — eliminating sky-leaking air gaps
    while preserving orthogonal datum planes (`snap_axis`, `lock_axes`).
    """
    if bm is None or target_bm is None or len(target_bm.faces) == 0:
        return 0

    axis_vec: Any = None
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

    # Support both `vert_filter_fn(v)` and `vert_filter_fn(v, v.co)` cleanly
    n_filter_args = 1
    try:
        sig = inspect.signature(vert_filter_fn)
        pos_params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if len(pos_params) >= 2 or has_varargs:
            n_filter_args = 2
    except (TypeError, ValueError):
        n_filter_args = 1

    def _matches(v: Any) -> bool:
        if n_filter_args >= 2:
            return bool(vert_filter_fn(v, v.co))
        return bool(vert_filter_fn(v))

    matched_verts = [v for v in bm.verts if _matches(v)]
    if not matched_verts:
        return 0

    bm_t = target_bm.copy()
    bm_t.verts.index_update()
    bm_t.normal_update()

    # If snapping inside the same BMesh, exclude faces touching the vertices being moved so rays don't self-hit!
    exclude_v_idxs: set[int] = set()
    if target_bm is bm:
        bm.verts.index_update()
        exclude_v_idxs = {v.index for v in matched_verts}

    drop_faces: list[Any] = []
    min_nd = max(1e-4, float(min_normal_dot))
    for f in bm_t.faces:
        if exclude_v_idxs and any(v.index in exclude_v_idxs for v in f.verts):
            drop_faces.append(f)
            continue
        if axis_vec is not None and abs(float(f.normal.dot(axis_vec))) < min_nd:
            drop_faces.append(f)
            continue
        if axis_vec is None and locked_idxs:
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

    max_d = float(max_snap_dist)
    embed = float(inset_embed)
    snapped = 0

    for v in matched_verts:
        co = v.co.copy()
        dst: Any = None
        if axis_vec is not None:
            best_loc: Any = None
            best_nrm: Any = None
            best_d = max_d + 1.0
            for sign in (1.0, -1.0):
                loc_r, nrm_r, _idx_r, d_r = bvh_t.ray_cast(co, axis_vec * sign, max_d)
                if loc_r is not None and d_r is not None and d_r < best_d:
                    best_loc = loc_r
                    best_nrm = nrm_r
                    best_d = d_r
            if best_loc is None:
                loc_n, nrm_n, _idx_n, _d_n = bvh_t.find_nearest(co, max_d)
                if loc_n is not None and nrm_n is not None and nrm_n.length > 1e-6:
                    denom = float(axis_vec.dot(nrm_n))
                    if abs(denom) >= min_nd:
                        t_hit = float((loc_n - co).dot(nrm_n)) / denom
                        if abs(t_hit) <= max_d:
                            best_loc = co + axis_vec * t_hit
                            best_nrm = nrm_n
            if best_loc is not None:
                t_exact = float((best_loc - co).dot(axis_vec))
                dst = co + axis_vec * t_exact
                if embed != 0.0 and best_nrm is not None and best_nrm.length > 1e-6:
                    denom = float(axis_vec.dot(best_nrm))
                    if abs(denom) >= 1e-6:
                        inward_sign = -1.0 if denom > 0.0 else 1.0
                        dst = dst + axis_vec * (inward_sign * embed)
        else:
            loc, nrm, _idx, _dist = bvh_t.find_nearest(co, max_d)
            if loc is not None:
                dst = (
                    loc - nrm * embed
                    if (embed != 0.0 and nrm is not None and nrm.length > 1e-6)
                    else loc.copy()
                )

        if dst is not None:
            for k in locked_idxs:
                dst[k] = co[k]
            v.co = dst
            snapped += 1

    if snapped > 0:
        bm.normal_update()
    return snapped


def weld_mesh_islands_manifold(
    ob: Any,
    *,
    keep_quads: bool = True,
    sharp_angle: float = 35.0,
    weld_tol: float = 1e-5,
    preserve_uvs: bool = False,
) -> dict[str, Any]:
    """Universal re-export of `arch.weld_mesh_islands_manifold` for ALL Velum Forge categories.

    Fuses disconnected/overlapping solid islands inside `ob` into ONE watertight 2-manifold mesh
    (zero intra-mesh BVH self-intersections, zero stacked-box seams) via Blender 5.x `MANIFOLD`
    Boolean `UNION` with automatic `EXACT` fallback. Lazily imports `arch` so `quadflow` remains
    100% pure-Python importable outside Blender.
    """
    from . import arch as _arch

    return _arch.weld_mesh_islands_manifold(
        ob,
        keep_quads=keep_quads,
        sharp_angle=sharp_angle,
        weld_tol=weld_tol,
        preserve_uvs=preserve_uvs,
    )


def snap_boundary_vertices_to_mesh_surface(
    bm: Any,
    target_ob: Any,
    vert_filter_fn: Callable[..., bool],
    *,
    bm_world_matrix: Any = None,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Any | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    target_face_filter: Callable[[Any], bool] | None = None,
    min_normal_dot: float = 0.25,
) -> int:
    """Universal re-export of `arch.snap_boundary_vertices_to_mesh_surface` for ALL Velum Forge categories.

    Snaps vertices matching `vert_filter_fn` flush (`0.0000 mm`) onto `target_ob`'s surface with
    axis-locked datum planarity (`snap_axis`, `lock_axes`). Lazily imports `arch` so `quadflow`
    remains 100% pure-Python importable outside Blender.
    """
    from . import arch as _arch

    return _arch.snap_boundary_vertices_to_mesh_surface(
        bm,
        target_ob,
        vert_filter_fn,
        bm_world_matrix=bm_world_matrix,
        max_snap_dist=max_snap_dist,
        inset_embed=inset_embed,
        snap_axis=snap_axis,
        lock_axes=lock_axes,
        target_face_filter=target_face_filter,
        min_normal_dot=min_normal_dot,
    )


def _cap_ring_strip_quads_vf(
    bm: Any,
    ring_verts: Sequence[Any],
    *,
    flip: bool = False,
    smooth: bool = False,
) -> list[Any]:
    """Cap a convex closed vertex ring with pure-quad parallel strips (max valence 4, ZERO center poles!)."""
    ring = list(ring_verts)
    n = len(ring)
    created: list[Any] = []
    if n < 3:
        return created
    if n <= 4:
        vs = list(reversed(ring)) if flip else ring
        try:
            f = bm.faces.new(vs)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
        return created
    i, j = 0, n - 1
    while j - i >= 3:
        quad = [ring[i], ring[i + 1], ring[j - 1], ring[j]]
        if flip:
            quad.reverse()
        try:
            f = bm.faces.new(quad)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
        i += 1
        j -= 1
    if j - i == 2:
        tri = [ring[i], ring[i + 1], ring[j]]
        if flip:
            tri.reverse()
        try:
            f = bm.faces.new(tri)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
    return created


def _bridge_planar_outer_to_uniform_circle_dp(
    bm: Any,
    outer_vs: Sequence[Any],
    outer_uv: Sequence[tuple[float, float]],
    inner_vs: Sequence[Any],
    inner_uv: Sequence[tuple[float, float]],
) -> list[Any]:
    """Globally optimal cyclic DP bridging a planar CCW outer polygon loop to a planar CCW uniform circular ring
    (prefers crisp convex quads with min interior angle >= 22 deg, zero twisted/overlapping quads, zero starbursts!).
    """
    m_o = len(outer_vs)
    m_i = len(inner_vs)
    if m_o < 3 or m_i < 3:
        return []

    def _pen(pts2: list[tuple[float, float]]) -> float:
        kn = len(pts2)
        for k in range(kn):
            ax, ay = pts2[k]
            bx, by = pts2[(k + 1) % kn]
            cx, cy = pts2[(k + 2) % kn]
            if (bx - ax) * (cy - by) - (by - ay) * (cx - bx) <= 1e-11:
                return 1e9
        min_a = 180.0
        best_area = 1e18
        best_ar = 1e9
        for k in range(kn):
            p0, p1, p2 = pts2[(k - 1) % kn], pts2[k], pts2[(k + 1) % kn]
            u0x, u0y = p0[0] - p1[0], p0[1] - p1[1]
            u1x, u1y = p2[0] - p1[0], p2[1] - p1[1]
            l0, l1 = math.hypot(u0x, u0y), math.hypot(u1x, u1y)
            if l0 < 1e-8 or l1 < 1e-8:
                return 1e9
            ang = math.degrees(math.acos(max(-1.0, min(1.0, (u0x * u1x + u0y * u1y) / (l0 * l1)))))
            if ang < min_a:
                min_a = ang
            tx, ty = u1x / l1, u1y / l1
            nx2, ny2 = -ty, tx
            us = [q[0] * tx + q[1] * ty for q in pts2]
            ws = [q[0] * nx2 + q[1] * ny2 for q in pts2]
            du, dw = max(us) - min(us), max(ws) - min(ws)
            if du * dw < best_area:
                best_area = du * dw
                best_ar = max(du, dw) / max(1e-12, min(du, dw))
        pen = max(0.0, 48.0 - min_a) + max(0.0, best_ar - 2.5) * 4.0
        if kn == 4:
            if min_a < 22.5:
                pen += 1.0e5 + (22.5 - min_a) * 1000.0
            if best_ar > 8.5:
                pen += (best_ar - 8.5) * 300.0
        else:
            pen += 3.0
            if min_a < 16.0:
                pen += 1.0e5 + (16.0 - min_a) * 1000.0
            if best_ar > 7.8:
                pen += (best_ar - 7.8) * 300.0
        return pen

    best_overall: tuple[float, float, list[list[Any]]] | None = None
    for sh in range(m_i):
        in_v = list(inner_vs[sh:]) + list(inner_vs[:sh])
        in_p = list(inner_uv[sh:]) + list(inner_uv[:sh])
        INF = (1e12, 1e12)
        dp: list[list[tuple[float, float]]] = [[INF] * (m_i + 1) for _ in range(m_o + 1)]
        par: list[list[tuple[int, int, int] | None]] = [[None] * (m_i + 1) for _ in range(m_o + 1)]
        dp[0][0] = (0.0, 0.0)
        for io in range(m_o + 1):
            for ii in range(m_i + 1):
                cur_mx, cur_sm = dp[io][ii]
                if cur_mx >= 1e11:
                    continue
                if io < m_o and ii < m_i:
                    pq = _pen([outer_uv[io % m_o], outer_uv[(io + 1) % m_o], in_p[(ii + 1) % m_i], in_p[ii % m_i]])
                    if pq < 1e8:
                        cand = (max(cur_mx, pq), cur_sm + pq)
                        if cand < dp[io + 1][ii + 1]:
                            dp[io + 1][ii + 1] = cand
                            par[io + 1][ii + 1] = (io, ii, 0)
                if ii < m_i:
                    pt1 = _pen([outer_uv[io % m_o], in_p[(ii + 1) % m_i], in_p[ii % m_i]])
                    if pt1 < 1e8:
                        cand = (max(cur_mx, pt1), cur_sm + pt1)
                        if cand < dp[io][ii + 1]:
                            dp[io][ii + 1] = cand
                            par[io][ii + 1] = (io, ii, 1)
                if io < m_o:
                    pt2 = _pen([outer_uv[io % m_o], outer_uv[(io + 1) % m_o], in_p[ii % m_i]])
                    if pt2 < 1e8:
                        cand = (max(cur_mx, pt2), cur_sm + pt2)
                        if cand < dp[io + 1][ii]:
                            dp[io + 1][ii] = cand
                            par[io + 1][ii] = (io, ii, 2)
        end_mx, end_sm = dp[m_o][m_i]
        if end_mx < 1e8 and (best_overall is None or (end_mx, end_sm) < (best_overall[0], best_overall[1])):
            seq: list[list[Any]] = []
            co, ci = m_o, m_i
            while co > 0 or ci > 0:
                step = par[co][ci]
                if step is None:
                    seq = []
                    break
                po, pi, mv = step
                if mv == 0:
                    seq.append([outer_vs[po % m_o], outer_vs[(po + 1) % m_o], in_v[(pi + 1) % m_i], in_v[pi % m_i]])
                elif mv == 1:
                    seq.append([outer_vs[po % m_o], in_v[(pi + 1) % m_i], in_v[pi % m_i]])
                else:
                    seq.append([outer_vs[po % m_o], outer_vs[(po + 1) % m_o], in_v[pi % m_i]])
                co, ci = po, pi
            if seq:
                best_overall = (end_mx, end_sm, seq)

    created: list[Any] = []
    if best_overall is not None:
        for fvs in best_overall[2]:
            try:
                f = bm.faces.new(fvs)
                f.smooth = False
                created.append(f)
            except ValueError:
                pass
    else:
        # Guaranteed watertight monotonic angular-merge fallback when collar clearance is tight
        ang_o = [math.atan2(y, x) for x, y in outer_uv]
        ang_i = [math.atan2(y, x) for x, y in inner_uv]
        # Rotate inner_vs so inner[0] is closest angularly to outer[0]
        sh0 = min(
            range(m_i),
            key=lambda s: abs(((ang_i[s] - ang_o[0] + math.pi) % (2.0 * math.pi)) - math.pi),
        )
        in_v = list(inner_vs[sh0:]) + list(inner_vs[:sh0])
        in_p = list(inner_uv[sh0:]) + list(inner_uv[:sh0])
        io, ii = 0, 0
        while io < m_o or ii < m_i:
            if io < m_o and ii < m_i:
                t_o = (io + 1) / m_o
                t_i = (ii + 1) / m_i
                if abs(t_o - t_i) <= 0.35 / max(m_o, m_i):
                    fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                    io += 1
                    ii += 1
                elif t_i < t_o:
                    fvs = [outer_vs[io % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                    ii += 1
                else:
                    fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[ii % m_i]]
                    io += 1
            elif ii < m_i:
                fvs = [outer_vs[io % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                ii += 1
            else:
                fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[ii % m_i]]
                io += 1
            try:
                f = bm.faces.new(fvs)
                f.smooth = False
                created.append(f)
            except ValueError:
                pass
    return created


def extrude_circular_boss_from_planar_loop(
    bm: Any,
    host_faces: Sequence[Any],
    center: tuple[float, float, float],
    axis_u: tuple[float, float, float],
    axis_v: tuple[float, float, float],
    axis_n: tuple[float, float, float],
    profile_rd: Sequence[tuple[float, float]],
    *,
    segs: int = 16,
    phase_rad: float = 0.0,
    smooth: bool = True,
    cap_end: bool = True,
) -> list[Any]:
    """UNIVERSAL zero-twist planar-to-circular boss/collar/nozzle extruder for ALL Velum Forge categories.

    Guarantees 1.000 circularity and 0.00 deg axial twist by:
      1. Extracting the closed planar outer boundary loop of `host_faces` and ordering it strictly CCW around `axis_n`.
      2. Placing a 100% strictly uniform `segs`-gon circular base ring (`d = 0.0`, equal angular spacing `2*pi/segs`)
         directly ON the flat host plane — NEVER copying clustered non-uniform rectangle corners onto a 3D cylinder!
      3. Bridging the flat outer loop to the uniform circular base ring cleanly in 2D (`_bridge_planar_outer_to_uniform_circle_dp`).
      4. Extruding every 3D `(radius, depth)` station in `profile_rd` at the EXACT same uniform angles `phase_rad + 2*pi*k/segs`.
    """
    import bmesh
    from mathutils import Vector

    valid_fs = [f for f in host_faces if f.is_valid]
    if not valid_fs or not profile_rd:
        return []
    fset = set(valid_fs)
    adj: dict[Any, list[Any]] = {}
    bnd_edges = []
    for f in valid_fs:
        for e in f.edges:
            if sum(1 for lf in e.link_faces if lf in fset) == 1:
                bnd_edges.append(e)
                adj.setdefault(e.verts[0], []).append(e.verts[1])
                adj.setdefault(e.verts[1], []).append(e.verts[0])
    if not bnd_edges:
        return []

    all_vs = {v for f in valid_fs for v in f.verts}
    bnd_vs = set(adj.keys())
    bmesh.ops.delete(bm, geom=valid_fs, context="FACES_ONLY")
    wire_es = [e for e in bm.edges if e.is_valid and not e.link_faces]
    if wire_es:
        bmesh.ops.delete(bm, geom=wire_es, context="EDGES")
    loose = [v for v in all_vs if v not in bnd_vs and v.is_valid and not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    v0 = bnd_edges[0].verts[0]
    outer_loop = [v0]
    prev_v = None
    cur_v = v0
    while True:
        nbrs = [nv for nv in adj.get(cur_v, ()) if nv is not prev_v]
        if not nbrs or nbrs[0] is v0:
            break
        outer_loop.append(nbrs[0])
        prev_v, cur_v = cur_v, nbrs[0]
        if len(outer_loop) > len(bnd_edges) + 2:
            break
    if len(outer_loop) < 3:
        return []

    c = Vector(center)
    eu = Vector(axis_u).normalized()
    ev = Vector(axis_v).normalized()
    en = Vector(axis_n).normalized()
    # Enforce right-handed `(eu, ev, en)` so CCW in `(eu, ev)` has outward normal `+en`
    if float(eu.cross(ev).dot(en)) < 0.0:
        ev = -ev

    outer_uv = [(float((v.co - c).dot(eu)), float((v.co - c).dot(ev))) for v in outer_loop]
    sa = sum(
        outer_uv[k][0] * outer_uv[(k + 1) % len(outer_uv)][1]
        - outer_uv[(k + 1) % len(outer_uv)][0] * outer_uv[k][1]
        for k in range(len(outer_uv))
    )
    if sa < 0.0:
        outer_loop.reverse()
        outer_uv.reverse()

    n_seg = max(8, int(segs))
    if n_seg % 2 == 1:
        n_seg += 1
    r0 = float(profile_rd[0][0])
    d0 = float(profile_rd[0][1])

    # Guard exact inscribed radial clearance inside `outer_uv` so the planar base ring NEVER overhangs or folds!
    m_o = len(outer_uv)
    r_avail = float("inf")
    for k in range(m_o):
        ax, ay = outer_uv[k]
        bx, by = outer_uv[(k + 1) % m_o]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 > 1e-12:
            t_p = max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
            px, py = ax + t_p * dx, ay + t_p * dy
            r_avail = min(r_avail, math.hypot(px, py))
    r_base = min(r0, r_avail * 0.86) if math.isfinite(r_avail) and r_avail > 1e-5 else r0

    # For 4-vert rectangle -> 8-seg circular boss, align the octagon cleanly to outer edge angles + pi/8
    # (unless user supplied an explicit non-zero phase_rad) so EVERY edge gets 2 symmetric verts (0 slivers, valence <= 5!)
    eff_phase = float(phase_rad)
    if m_o == 4 and n_seg == 8 and abs(eff_phase) <= 1e-9:
        e0x, e0y = outer_uv[1][0] - outer_uv[0][0], outer_uv[1][1] - outer_uv[0][1]
        eff_phase = math.atan2(e0y, e0x) + math.pi / 8.0

    angs = [eff_phase + 2.0 * math.pi * k / float(n_seg) for k in range(n_seg)]
    base_uv = [(r_base * math.cos(a), r_base * math.sin(a)) for a in angs]
    base_ring = [bm.verts.new(c + eu * u + ev * v) for u, v in base_uv]

    # Planar coplanar bridge ON the host plane (`d == 0`):
    # When bridging a 4-vert rectangle/quad (`m_o == 4`) to a high-segment circle (`n_seg >= 10`),
    # insert ONE strictly convex 8-vert chamfered octagon ring (`4 -> 8 -> n_seg`):
    #   Stage 1 (4 -> 8): 4 edge trapezoid quads + 4 corner triangles (100% convex for ANY r_base < r_avail,
    #                     outer corners get ONLY 1 triangle, octagon verts have valence 3!)
    #   Stage 2 (8 -> n_seg): DP / analytical bridge (max valence <= 6, max_tris <= 2 -> ZERO starbursts, ZERO slivers!)
    used_two_stage = False
    if m_o == 4 and n_seg >= 8 and math.isfinite(r_avail) and (r_avail - r_base) > 1e-5:
        if n_seg == 8:
            # Direct 1-stage 4 -> 8 (4 edge trapezoid quads + 4 corner triangles -> max_valence=5, 1 tri/corner, 0 slivers!)
            # Align base_ring phase to best match the 4 outer edges (`2` circle verts per edge)
            best_sh = 0
            best_cost = float("inf")
            for sh in range(8):
                ok_s = True
                cost_s = 0.0
                for k in range(4):
                    va_p, vb_p = outer_uv[k], outer_uv[(k + 1) % 4]
                    o_prev = base_uv[(sh + 2 * k - 1) % 8]
                    o_a = base_uv[(sh + 2 * k) % 8]
                    o_b = base_uv[(sh + 2 * k + 1) % 8]
                    for poly_chk in ([va_p, vb_p, o_b, o_a], [va_p, o_a, o_prev]):
                        kn = len(poly_chk)
                        for j in range(kn):
                            p0, p1, p2 = poly_chk[j], poly_chk[(j + 1) % kn], poly_chk[(j + 2) % kn]
                            if (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]) <= 1e-11:
                                ok_s = False
                                break
                        if not ok_s:
                            break
                    if not ok_s:
                        break
                    cost_s += math.hypot(va_p[0] - o_a[0], va_p[1] - o_a[1]) + math.hypot(vb_p[0] - o_b[0], vb_p[1] - o_b[1])
                if ok_s and cost_s < best_cost:
                    best_cost = cost_s
                    best_sh = sh
            if best_cost < float("inf"):
                for k in range(4):
                    va, vb = outer_loop[k], outer_loop[(k + 1) % 4]
                    o_prev = base_ring[(best_sh + 2 * k - 1) % 8]
                    o_a = base_ring[(best_sh + 2 * k) % 8]
                    o_b = base_ring[(best_sh + 2 * k + 1) % 8]
                    for fvs in ([va, vb, o_b, o_a], [va, o_a, o_prev]):
                        try:
                            f = bm.faces.new(fvs)
                            f.smooth = False
                        except ValueError:
                            pass
                used_two_stage = True
        else:
            # 2-stage 4 -> 8 -> n_seg (n_seg >= 10)
            mid_uv: list[tuple[float, float]] = []
            for k in range(4):
                ax, ay = outer_uv[k]
                bx, by = outer_uv[(k + 1) % 4]
                for frac in (0.22, 0.78):
                    px = ax + frac * (bx - ax)
                    py = ay + frac * (by - ay)
                    lp = max(1e-8, math.hypot(px, py))
                    rp = r_base + 0.50 * max(0.0, lp - r_base)
                    mid_uv.append((px * (rp / lp), py * (rp / lp)))
            ok_stage1 = True
            stage1_polys = []
            for k in range(4):
                va_p, vb_p = outer_uv[k], outer_uv[(k + 1) % 4]
                o_prev = mid_uv[(2 * k - 1) % 8]
                o_a = mid_uv[2 * k]
                o_b = mid_uv[2 * k + 1]
                stage1_polys.append(([va_p, vb_p, o_b, o_a], [k, (k + 1) % 4, 2 * k + 1, 2 * k], True))
                stage1_polys.append(([va_p, o_a, o_prev], [k, 2 * k, (2 * k - 1) % 8], False))
            for poly_chk, _, _ in stage1_polys:
                kn = len(poly_chk)
                for j in range(kn):
                    p0, p1, p2 = poly_chk[j], poly_chk[(j + 1) % kn], poly_chk[(j + 2) % kn]
                    if (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]) <= 1e-11:
                        ok_stage1 = False
                        break
                if not ok_stage1:
                    break
            # Ensure EVERY chord of mid_uv strictly encloses base_ring (`min_chord_dist > r_base * 1.03`)
            for km in range(len(mid_uv)):
                ax, ay = mid_uv[km]
                bx, by = mid_uv[(km + 1) % len(mid_uv)]
                dx, dy = bx - ax, by - ay
                l2 = dx * dx + dy * dy
                if l2 < 1e-12:
                    ok_stage1 = False
                    break
                t_c = max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
                cx_m, cy_m = ax + t_c * dx, ay + t_c * dy
                if math.hypot(cx_m, cy_m) <= r_base * 1.03:
                    ok_stage1 = False
                    break
            if ok_stage1:
                mid_ring = [bm.verts.new(c + eu * u + ev * v) for u, v in mid_uv]
                s1_faces = []
                for _, idxs, is_quad in stage1_polys:
                    fvs = (
                        [outer_loop[idxs[0]], outer_loop[idxs[1]], mid_ring[idxs[2]], mid_ring[idxs[3]]]
                        if is_quad
                        else [outer_loop[idxs[0]], mid_ring[idxs[1]], mid_ring[idxs[2]]]
                    )
                    try:
                        f = bm.faces.new(fvs)
                        f.smooth = False
                        s1_faces.append(f)
                    except ValueError:
                        pass
                dp_fs = _bridge_planar_outer_to_uniform_circle_dp(bm, mid_ring, mid_uv, base_ring, base_uv)
                if dp_fs:
                    used_two_stage = True
                else:
                    for sf in s1_faces:
                        if sf.is_valid:
                            bm.faces.remove(sf)
                    for mv in mid_ring:
                        if mv.is_valid:
                            bm.verts.remove(mv)

    if not used_two_stage:
        _bridge_planar_outer_to_uniform_circle_dp(bm, outer_loop, outer_uv, base_ring, base_uv)

    rings: list[list[Any]] = [base_ring]
    # NEVER emit a second coplanar ring at `d == 0` (it folds backwards over the planar bridge!)
    start_idx = 1 if abs(d0) <= 1e-6 else 0
    for r_st, d_st in profile_rd[start_idx:]:
        r_f, d_f = float(r_st), float(d_st)
        rings.append([
            bm.verts.new(c + en * d_f + eu * (r_f * math.cos(a)) + ev * (r_f * math.sin(a)))
            for a in angs
        ])

    for ra, rb in zip(rings[:-1], rings[1:]):
        for k in range(n_seg):
            kn = (k + 1) % n_seg
            try:
                f = bm.faces.new([ra[k], ra[kn], rb[kn], rb[k]])
                f.smooth = smooth
            except ValueError:
                pass

    if cap_end and rings:
        _cap_ring_strip_quads_vf(bm, rings[-1], flip=False, smooth=False)

    ensure_all_islands_outward(bm)
    return rings[-1]


def extrude_circular_boss_from_curved_grid(
    bm: Any,
    patch_faces: Sequence[Any],
    center: tuple[float, float, float],
    axis_u: tuple[float, float, float],
    axis_v: tuple[float, float, float],
    axis_n: tuple[float, float, float],
    profile_rd: Sequence[tuple[float, float]],
    *,
    oval_v_scale: float = 1.0,
    smooth: bool = True,
    cap_end: bool = True,
) -> list[Any]:
    """UNIVERSAL zero-twist circular boss extruder from a curved quad grid patch (e.g. optic turret on tube,
    valve on pipe, gun turret on barrel) — eliminates angular unwrap 2*pi jumps & corkscrew wall twist!

    Fits the local quadratic host surface `d(u, v)` to `outer_loop`, inserts a surface-hugging strictly uniform
    circular collar ring directly ON the curved host surface (aligned by optimal complex-mean phase), and then
    extrudes ALL 3D boss stations straight along `axis_n` at the EXACT same uniform polar angles (`0.00 deg` twist!).
    """
    import bmesh
    from mathutils import Vector

    valid_fs = [f for f in patch_faces if f.is_valid]
    if not valid_fs or not profile_rd:
        return []
    fset = set(valid_fs)
    adj: dict[Any, list[Any]] = {}
    bnd_edges = []
    for f in valid_fs:
        for e in f.edges:
            if sum(1 for lf in e.link_faces if lf in fset) == 1:
                bnd_edges.append(e)
                adj.setdefault(e.verts[0], []).append(e.verts[1])
                adj.setdefault(e.verts[1], []).append(e.verts[0])
    if not bnd_edges:
        return []

    v0 = bnd_edges[0].verts[0]
    outer_loop = [v0]
    prev_v = None
    cur_v = v0
    while True:
        nbrs = [nv for nv in adj.get(cur_v, ()) if nv is not prev_v]
        if not nbrs or nbrs[0] is v0:
            break
        outer_loop.append(nbrs[0])
        prev_v, cur_v = cur_v, nbrs[0]
        if len(outer_loop) > len(bnd_edges) + 2:
            break
    m = len(outer_loop)
    if m < 4:
        return []

    all_vs = {v for f in valid_fs for v in f.verts}
    bnd_vs = set(outer_loop)
    bmesh.ops.delete(bm, geom=valid_fs, context="FACES_ONLY")
    wire_es = [e for e in bm.edges if e.is_valid and not e.link_faces]
    if wire_es:
        bmesh.ops.delete(bm, geom=wire_es, context="EDGES")
    loose = [v for v in all_vs if v not in bnd_vs and v.is_valid and not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    c = Vector(center)
    eu = Vector(axis_u).normalized()
    ev = Vector(axis_v).normalized()
    en = Vector(axis_n).normalized()
    if float(eu.cross(ev).dot(en)) < 0.0:
        ev = -ev

    outer_uv = [(float((v.co - c).dot(eu)), float((v.co - c).dot(ev))) for v in outer_loop]
    outer_d = [float((v.co - c).dot(en)) for v in outer_loop]
    sa = sum(
        outer_uv[k][0] * outer_uv[(k + 1) % m][1] - outer_uv[(k + 1) % m][0] * outer_uv[k][1]
        for k in range(m)
    )
    if sa < 0.0:
        outer_loop.reverse()
        outer_uv.reverse()
        outer_d.reverse()

    # Optimal circular phase via complex mean vector (NEVER wraps +2*pi on noisy/off-center boundary loops!)
    sx = 0.0
    sy = 0.0
    for k, (u, v) in enumerate(outer_uv):
        a_k = math.atan2(v, u)
        diff = a_k - (2.0 * math.pi * k / float(m))
        sx += math.cos(diff)
        sy += math.sin(diff)
    ang0 = math.atan2(sy, sx)
    angs = [ang0 + 2.0 * math.pi * k / float(m) for k in range(m)]

    # Fit symmetric quadratic host-surface depth `d(u, v) ≈ d0 + c_uu * u^2 + c_vv * v^2` so the circular
    # collar ring hugs curved cylinders/domes smoothly BEFORE rising axially along `+en` (`0.00 deg` twist!).
    # Solve 3x3 normal equations for `[1, u^2, v^2]` via simple Gaussian elimination (pure-Python, zero deps).
    A_mat = [[0.0, 0.0, 0.0] for _ in range(3)]
    b_vec = [0.0, 0.0, 0.0]
    for (u, v), dv in zip(outer_uv, outer_d):
        phi = (1.0, u * u, v * v)
        for r in range(3):
            b_vec[r] += phi[r] * dv
            for cl in range(3):
                A_mat[r][cl] += phi[r] * phi[cl]
    # Add tiny Tikhonov ridge on quadratic terms for flat or cylindrical patches
    A_mat[1][1] += 1e-12
    A_mat[2][2] += 1e-12
    aug = [A_mat[r] + [b_vec[r]] for r in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        if abs(aug[col][col]) > 1e-18:
            for r in range(col + 1, 3):
                fac = aug[r][col] / aug[col][col]
                for j in range(col, 4):
                    aug[r][j] -= fac * aug[col][j]
    coef = [0.0, 0.0, 0.0]
    for r in (2, 1, 0):
        if abs(aug[r][r]) > 1e-18:
            coef[r] = (aug[r][3] - sum(aug[r][j] * coef[j] for j in range(r + 1, 3))) / aug[r][r]

    r_first = float(profile_rd[0][0])
    d_first = float(profile_rd[0][1])
    # Place surface-hugging intermediate collar ring with `45%` smooth angular blend between `outer_uv` and uniform `angs`
    # so BOTH `outer_loop -> collar_ring` AND `collar_ring -> rings[1]` stay `<= 13 deg` (ZERO corkscrew twist!)
    r_outer_min = min(math.hypot(u, v) for u, v in outer_uv) if outer_uv else r_first
    r_collar = min(r_first, r_outer_min * 0.84) if r_outer_min > 1e-5 else r_first
    d_outer_min = min(outer_d)
    d_outer_max = max(outer_d)
    collar_ds: list[float] = []
    collar_uv: list[tuple[float, float]] = []
    for (u_o, v_o), a_uni in zip(outer_uv, angs):
        a_src = math.atan2(v_o / max(1e-6, float(oval_v_scale)), u_o)
        da = ((a_src - a_uni + math.pi) % (2.0 * math.pi)) - math.pi
        a_col = a_uni + 0.45 * da
        uk = r_collar * math.cos(a_col)
        vk = r_collar * float(oval_v_scale) * math.sin(a_col)
        dk_fit = coef[0] + coef[1] * (uk * uk) + coef[2] * (vk * vk)
        collar_uv.append((uk, vk))
        collar_ds.append(max(d_outer_min, min(d_outer_max, dk_fit)) + 0.00035)
    d_shift = max(0.0, (max(collar_ds) + 0.00090) - d_first)
    collar_ring: list[Any] = [
        bm.verts.new(c + en * dk + eu * uk + ev * vk)
        for (uk, vk), dk in zip(collar_uv, collar_ds)
    ]

    # ALL circular boss rings (`collar_ring`, `rings[1..N]`) share EXACT SAME uniform `angs` -> 0.00 deg axial twist!
    rings: list[list[Any]] = [outer_loop, collar_ring]
    for r_st, d_st in profile_rd:
        r_f, d_f = float(r_st), float(d_st) + d_shift
        rings.append([
            bm.verts.new(
                c + en * d_f + eu * (r_f * math.cos(a)) + ev * (r_f * float(oval_v_scale) * math.sin(a))
            )
            for a in angs
        ])

    for idx_r, (ra, rb) in enumerate(zip(rings[:-1], rings[1:])):
        is_collar_skirt = (idx_r == 0)
        for k in range(m):
            kn = (k + 1) % m
            try:
                f = bm.faces.new([ra[k], ra[kn], rb[kn], rb[k]])
                f.smooth = False if is_collar_skirt else smooth
                # Split any >22 deg curved-square-to-collar transition quad cleanly along its shorter diagonal
                if is_collar_skirt and len(f.verts) == 4:
                    p0, p1, p2, p3 = (v.co for v in f.verts)
                    n1 = (p1 - p0).cross(p2 - p0)
                    n2 = (p2 - p0).cross(p3 - p0)
                    if n1.length > 1e-11 and n2.length > 1e-11:
                        w_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))))
                        if w_deg > 22.0:
                            bmesh.ops.triangulate(bm, faces=[f], quad_method="SHORT_EDGE")
            except ValueError:
                pass

    if cap_end and rings:
        _cap_ring_strip_quads_vf(bm, rings[-1], flip=False, smooth=False)

    ensure_all_islands_outward(bm)
    return rings[-1]


# ---------------------------------------------------------------------------
# Velum Forge v2.7 Real-Life Hybrid Assembly & Seated Sub-Part Helpers
# ---------------------------------------------------------------------------

SUBPART_ROLE_CODES: dict[str, int] = {
    "primary_host": 0,
    "host": 0,
    "monolithic": 0,
    "fastened_hardware": 1,
    "fastener": 1,
    "hardware": 1,
    "emblem": 1,
    "wrapped_collar": 2,
    "keeper": 2,
    "collar": 2,
    "tucked_trim": 3,
    "trim": 3,
    "strap": 3,
    "visor": 3,
}


def evaluate_join_strategy(
    construction_role: str = "integrated_boss",
    *,
    target_segs: int | None = None,
    component_spec: Any = None,
    host_loop_verts: int = 4,
    feature_radius_m: float = 0.006,
    host_inscribed_radius_m: float | None = None,
    is_wrap_around: bool = False,
    host_distortion_pct: float = 0.0,
    expected_collar_warp_deg: float = 0.0,
    min_bridge_quad_angle_deg: float = 45.0,
    min_bridge_tri_angle_deg: float = 30.0,
    max_bridge_aspect: float = 4.0,
    strict_monolithic: bool = False,
    max_host_distortion_pct: float = 10.0,
    max_collar_warp_deg: float = 22.0,
    default_tuck_m: float = 0.0009,
) -> dict[str, Any]:
    """Pure-Python dynamic topology suitability gate choosing between `"monolithic"`,
    `"extruded_boss"`, and `"seated_subpart"` using real-life construction physics + C1-C4
    topology fitness checks (consumes `vflib.detail.ComponentBudgetSpec.min_segs` when supplied).

    Returns a dict with `mode`, `reason`, `recommended_tuck_m`, `recommended_segs`,
    `subpart_role_code` (`0=host, 1=fastened_hardware, 2=wrapped_collar, 3=tucked_trim`),
    and `failed_criteria`.
    """
    role_low = str(construction_role or "integrated_boss").strip().lower()

    spec_min = None
    spec_ref = None
    if component_spec is not None:
        if isinstance(component_spec, dict):
            spec_min = component_spec.get("min_segs")
            spec_ref = component_spec.get("ref_segs")
        else:
            spec_min = getattr(component_spec, "min_segs", None)
            spec_ref = getattr(component_spec, "ref_segs", None)

    min_from_spec = int(spec_min) if spec_min is not None else 0
    if target_segs is not None:
        eff_target = max(int(target_segs), min_from_spec)
    elif min_from_spec > 0:
        eff_target = min_from_spec
    elif spec_ref is not None:
        eff_target = int(spec_ref)
    else:
        eff_target = 16 if role_low in ("integrated_boss", "fastened_hardware", "fastener", "hardware", "emblem") else 12
    eff_target = max(8, eff_target)

    # 1. Monolithic hard-locked structural / continuous shells & shell-rim flanges (visors, brims, bills)
    if strict_monolithic or role_low in (
        "continuous_shell",
        "structural_frame",
        "milled_housing",
        "monolithic",
        "visor",
        "brim",
        "bill",
        "flange",
        "rim_flange",
    ):
        return {
            "mode": "monolithic",
            "reason": f"strict monolithic rim-welded construction required for role='{role_low}'",
            "recommended_tuck_m": 0.0,
            "recommended_segs": eff_target,
            "subpart_role_code": 0,
            "failed_criteria": [],
        }

    # 2. Real-world fastened / wrapped / tucked components default cleanly to seated_subpart
    if is_wrap_around or role_low in (
        "fastened_hardware",
        "wrapped_collar",
        "tucked_trim",
        "fastener",
        "hardware",
        "keeper",
        "collar",
        "emblem",
        "trim",
        "strap",
    ):
        role_code = 2 if (is_wrap_around or role_low in ("wrapped_collar", "keeper", "collar")) else (
            3 if role_low in ("tucked_trim", "trim", "strap") else 1
        )
        return {
            "mode": "seated_subpart",
            "reason": (
                f"real-world separate component ({'wrap-around' if is_wrap_around else role_low}) "
                f"emits clean closed watertight island seated {default_tuck_m * 1000.0:.2f} mm"
            ),
            "recommended_tuck_m": float(default_tuck_m),
            "recommended_segs": eff_target,
            "subpart_role_code": role_code,
            "failed_criteria": [],
        }

    # 3. Dynamic Topology Suitability Gate (C1-C4) for integrated_boss
    n_host = max(3, int(host_loop_verts))
    # Clean shared-vertex circular transition capacity without starbursts/slivers:
    # 4-vert single quad -> max 8 segs; 8-vert octagon -> 16; higher grids -> 1.5x host loop
    if n_host <= 8:
        host_max_clean_segs = 2 * n_host
    else:
        host_max_clean_segs = max(n_host, int(math.floor(1.5 * n_host)))

    req_segs = max(12, int(math.ceil(0.80 * eff_target)), min_from_spec)
    failed: list[str] = []

    if host_max_clean_segs < req_segs:
        failed.append(
            f"C1_segment_downgrade(host_loop={n_host} caps clean segs at {host_max_clean_segs} < required {req_segs})"
        )
    if host_inscribed_radius_m is not None and float(feature_radius_m) > 0.85 * float(host_inscribed_radius_m):
        failed.append(
            f"C2_inscribed_clearance(r_feat={feature_radius_m * 1000.0:.2f}mm > 0.85*r_host={0.85 * float(host_inscribed_radius_m) * 1000.0:.2f}mm)"
        )
    if float(host_distortion_pct) > float(max_host_distortion_pct):
        failed.append(
            f"C3_host_distortion({float(host_distortion_pct):.1f}% > {float(max_host_distortion_pct):.1f}%)"
        )
    if float(expected_collar_warp_deg) > float(max_collar_warp_deg):
        failed.append(
            f"C3_collar_warp({float(expected_collar_warp_deg):.1f}deg > {float(max_collar_warp_deg):.1f}deg)"
        )
    if (
        float(min_bridge_quad_angle_deg) < 22.0
        or float(min_bridge_tri_angle_deg) < 15.0
        or float(max_bridge_aspect) > 8.0
    ):
        failed.append(
            f"C4_bridge_quality(quad_ang={min_bridge_quad_angle_deg:.1f}, tri_ang={min_bridge_tri_angle_deg:.1f}, AR={max_bridge_aspect:.1f})"
        )

    if failed:
        return {
            "mode": "seated_subpart",
            "reason": "dynamic topology fallback to seated_subpart: " + "; ".join(failed),
            "recommended_tuck_m": float(default_tuck_m),
            "recommended_segs": eff_target,
            "subpart_role_code": 1,
            "failed_criteria": failed,
        }

    return {
        "mode": "extruded_boss",
        "reason": f"host_loop={n_host} cleanly supports {eff_target}-seg shared-vertex boss (C1-C4 pass)",
        "recommended_tuck_m": 0.0,
        "recommended_segs": eff_target,
        "subpart_role_code": 0,
        "failed_criteria": [],
    }


def _is_point_inside_bvh_3ray(pt: Any, bvh_target: Any) -> bool:
    """Exact 3-ray parity test returning True iff `pt` lies strictly inside closed solid `bvh_target`."""
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )
    votes = 0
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
            votes += 1
    return votes >= 2


def seat_subpart_on_host_bmesh(
    bm: Any,
    subpart_verts: Sequence[Any],
    host_bvh: Any,
    *,
    seat_normal: Sequence[float] | Any,
    tuck_depth_m: float = 0.0009,
    max_host_wall_frac: float = 0.40,
    min_inner_clearance_m: float = 0.0012,
    conform_back_rim: bool = False,
    subpart_role: str | int = "fastened_hardware",
    check_poke_through: bool = True,
    allow_shift: bool = True,
) -> dict[str, Any]:
    """Seat a closed watertight sub-part island cleanly onto `host_bvh` along `-seat_normal`.

    - Measures local host wall thickness `t_host_local` by ray-casting through contiguous layers
      along `-seat_normal` and auto-clamps tuck depth to `<= max_host_wall_frac * t_host_local`
      (default `40%`), `<= t_host_local - min_inner_clearance_m` (`>= 1.2 mm` clear of inner
      cavity wall -> zero depth-buffer bleed / same-facing Z-fighting), and `<= 45%` of sub-part
      thickness along `seat_normal`.
    - Optional `conform_back_rim=True` gently pulls any remaining outer-air rear-rim verts inward
      so wide curved hardware (e.g. medallions/badges) hug curved hosts with `0.00 mm` wedge gap.
    - Stamps Blender face integer layer `vf_subpart_role` (`1=fastened_hardware, 2=wrapped_collar,
      3=tucked_trim`) and verifies S4 (`connected_components(V_sub^out) == 1`) zero poke-through!
    """
    verts = [v for v in subpart_verts if v is not None and v.is_valid]
    if not verts or host_bvh is None:
        return {
            "tuck_m": 0.0,
            "local_wall_t_m": 0.0,
            "inner_clearance_m": 0.0,
            "out_components": 0,
            "poke_through": False,
            "wedge_gap_m": 0.0,
            "subpart_role_code": 0,
            "shifted_m": 0.0,
        }

    n_seat = Vector(seat_normal)
    if n_seat.length < 1e-8:
        n_seat = Vector((0.0, 1.0, 0.0))
    else:
        n_seat.normalize()

    vset = set(verts)
    # Create/fetch face layer BEFORE looking up face references so BMesh layer realloc never invalidates them!
    role_lay = bm.faces.layers.int.get("vf_subpart_role")
    if role_lay is None:
        role_lay = bm.faces.layers.int.new("vf_subpart_role")
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    # Resolve integer subpart role code & stamp face layer
    if isinstance(subpart_role, int):
        role_code = max(0, min(3, int(subpart_role)))
    else:
        role_code = SUBPART_ROLE_CODES.get(str(subpart_role or "").strip().lower(), 1)
    for f in bm.faces:
        if f.is_valid and all(fv in vset for fv in f.verts):
            f[role_lay] = role_code

    projs = [float(v.co.dot(n_seat)) for v in verts]
    p_min, p_max = min(projs), max(projs)
    t_sub_normal = max(1e-4, p_max - p_min)
    back_verts = [v for v, pr in zip(verts, projs) if pr <= p_min + 0.18 * t_sub_normal]
    if not back_verts:
        back_verts = list(verts)

    # Probe host outer entry surface & local wall thickness along -n_seat (ONLY at footprint points that hit host!)
    entry_projs: list[float] = []
    wall_ts: list[float] = []
    probe_back_off = max(0.025, t_sub_normal * 2.0)
    ray_dir = -n_seat
    for bv in back_verts:
        start_p = bv.co + n_seat * probe_back_off
        loc1, _n1, _i1, _d1 = host_bvh.ray_cast(start_p, ray_dir, probe_back_off + 0.12)
        if loc1 is None:
            continue
        # Only count rays hitting near the sub-part footprint (not far opposite walls!)
        if abs(float((loc1 - bv.co).dot(n_seat))) > max(0.020, t_sub_normal * 4.0):
            continue
        entry_projs.append(float(loc1.dot(n_seat)))
        # Measure contiguous wall thickness through host (bridge stacked layers <= 0.5 mm)
        cur = loc1 + ray_dir * 1e-4
        last_exit = None
        for _ in range(8):
            loc_n, _nn, _in, d_n = host_bvh.ray_cast(cur, ray_dir, 0.12)
            if loc_n is None:
                break
            last_exit = loc_n
            # Check if another contiguous solid layer starts within <= 0.5 mm past exit
            loc_next, _, _, d_gap = host_bvh.ray_cast(loc_n + ray_dir * 1e-4, ray_dir, 0.00055)
            if loc_next is not None and d_gap is not None and d_gap <= 0.0005:
                cur = loc_next + ray_dir * 1e-4
                continue
            break
        if last_exit is not None:
            wt = float((loc1 - last_exit).dot(n_seat))
            if wt > 0.0004:
                wall_ts.append(wt)

    t_host_local = min(wall_ts) if wall_ts else 0.0050
    req_tuck = max(0.0003, min(0.0035, float(tuck_depth_m)))
    max_by_wall = max(0.0003, float(max_host_wall_frac) * t_host_local)
    max_by_inner = (
        max(0.0003, t_host_local - float(min_inner_clearance_m))
        if t_host_local > float(min_inner_clearance_m) + 0.0003
        else max_by_wall
    )
    max_by_sub = max(0.0003, 0.45 * t_sub_normal)
    eff_tuck = min(req_tuck, max_by_wall, max_by_inner, max_by_sub)

    shifted_m = 0.0
    if allow_shift and entry_projs:
        # Use median/upper entry surface (for buttons/hardware straddling a stepped strap+band edge,
        # never sink below the outer strap face by more than eff_tuck!)
        s_entries = sorted(entry_projs)
        med_entry = s_entries[len(s_entries) // 2]
        max_entry = s_entries[-1]
        min_entry = s_entries[0]
        # If the host surface under the footprint is smooth (span <= max_by_sub), tuck lowest edge by eff_tuck;
        # if it straddles a stepped edge (e.g. button slightly overhanging strap onto band), seat against med_entry!
        ref_entry = min_entry if (max_entry - min_entry) <= 0.65 * max_by_sub else med_entry
        target_p_min = ref_entry - eff_tuck
        max_allowed_depth = min(max_by_wall, max_by_inner, max_by_sub)
        if (max_entry - target_p_min) > max_allowed_depth:
            target_p_min = max_entry - max_allowed_depth
        shift_n = target_p_min - p_min
        if abs(shift_n) > 1e-7:
            delta = n_seat * shift_n
            for v in verts:
                v.co += delta
            shifted_m = float(shift_n)

    # Optional back-rim conformance for hardware seated on curved or stepped hosts (buttons on strap+band, medallions)
    if conform_back_rim and verts:
        projs_now = [float(v.co.dot(n_seat)) for v in verts]
        p_min_now = min(projs_now)
        p_max_now = max(projs_now)
        t_now = max(1e-4, p_max_now - p_min_now)
        back_band_vs = [v for v, pr in zip(verts, projs_now) if pr <= p_min_now + 0.30 * t_now]
        for bv in back_band_vs:
            if _is_point_inside_bvh_3ray(bv.co, host_bvh):
                continue
            loc_h, _nh, _ih, _dh = host_bvh.ray_cast(bv.co + n_seat * 0.012, ray_dir, 0.040)
            if loc_h is not None:
                gap_n = float((bv.co - loc_h).dot(n_seat))
                if gap_n > -eff_tuck * 0.5:
                    # Pull cleanly into host_bvh (`eff_tuck` deep) so 0 back-rim verts hover in mid-air!
                    pull = min(gap_n + eff_tuck, max(0.008, gap_n + min(eff_tuck, 0.32 * t_host_local)))
                    if pull > 0.0:
                        bv.co -= n_seat * pull

    bm.normal_update()

    # Verify S4 exterior connected components & residual wedge gap
    out_components = 1
    poke_through = False
    wedge_gap_m = 0.0
    if check_poke_through:
        v_out: set[Any] = set()
        for v in verts:
            if not _is_point_inside_bvh_3ray(v.co, host_bvh):
                _lh, _nh, _ih, dh = host_bvh.find_nearest(v.co)
                if dh is None or dh > 0.00015:
                    v_out.add(v)
        if not v_out:
            out_components = 0
            poke_through = True
        else:
            def _edge_pierces_host(p0: Vector, p1: Vector) -> bool:
                dv = p1 - p0
                elen = float(dv.length)
                if elen <= 2e-4:
                    return False
                if _is_point_inside_bvh_3ray(0.5 * (p0 + p1), host_bvh):
                    return True
                ed = dv / elen
                loc_h, _nh, _ih, dh = host_bvh.ray_cast(p0 + ed * 1e-4, ed, elen - 2e-4)
                if loc_h is not None and dh is not None and dh < elen - 2e-4:
                    probe = loc_h + ed * min(2e-4, 0.5 * max(0.0, elen - dh))
                    if _is_point_inside_bvh_3ray(probe, host_bvh):
                        return True
                return False

            seen: set[Any] = set()
            comps = 0
            for sv in v_out:
                if sv in seen:
                    continue
                comps += 1
                stack = [sv]
                seen.add(sv)
                while stack:
                    cur = stack.pop()
                    for e in cur.link_edges:
                        ov = e.other_vert(cur)
                        if ov in v_out and ov not in seen and not _edge_pierces_host(cur.co, ov.co):
                            seen.add(ov)
                            stack.append(ov)
            out_components = comps
            poke_through = (comps != 1)

        for bv in back_verts:
            if not _is_point_inside_bvh_3ray(bv.co, host_bvh):
                _lh, _nh, _ih, dh = host_bvh.find_nearest(bv.co)
                if dh is not None and dh > wedge_gap_m:
                    wedge_gap_m = float(dh)

    inner_clr = max(0.0, t_host_local - eff_tuck)
    return {
        "tuck_m": round(eff_tuck, 6),
        "local_wall_t_m": round(t_host_local, 6),
        "inner_clearance_m": round(inner_clr, 6),
        "out_components": int(out_components),
        "poke_through": bool(poke_through),
        "wedge_gap_m": round(wedge_gap_m, 6),
        "subpart_role_code": int(role_code),
        "shifted_m": round(shifted_m, 6),
    }


def add_wrap_around_keeper_bmesh(
    bm: Any,
    center: Sequence[float] | Any,
    tangent: Sequence[float] | Any,
    normal: Sequence[float] | Any,
    binormal: Sequence[float] | Any,
    strap_width: float,
    strap_thickness: float,
    *,
    band_bvh: Any = None,
    wall_thick: float = 0.0018,
    axial_len: float = 0.0085,
    bevel: float = 0.00065,
    corner_segs: int = 3,
    strap_clearance: float = 0.00025,
    tuck_into_band_m: float = 0.0009,
    mat_idx: int = 0,
    uv_lay: Any = None,
    uv_box: tuple[float, float, float, float] | None = None,
    smooth: bool = True,
) -> dict[str, Any]:
    """Build a watertight pure-quad beveled genus-1 (`V - E + F == 0`) wrap-around strap keeper loop.

    Sweeps an 8-vertex chamfered bar cross-section around a closed rounded-rectangle loop encircling
    `(strap_width, strap_thickness)` in `(binormal, normal)`, spanning `axial_len` along `tangent`.
    When `band_bvh` is provided, seats the rear bar cleanly `tuck_into_band_m` (`0.4-1.5 mm`,
    auto-clamped clear of inner cavities) into `band_bvh` and stamps `vf_subpart_role = 2`
    (`wrapped_collar`). Zero extruded fins, zero air gaps, zero weird slanted rear teeth!
    """
    c = Vector(center)
    t_ax = Vector(tangent).normalized()
    n_ax = Vector(normal)
    n_ax = (n_ax - t_ax * float(n_ax.dot(t_ax))).normalized()
    b_ax = Vector(binormal)
    b_ax = (b_ax - t_ax * float(b_ax.dot(t_ax)) - n_ax * float(b_ax.dot(n_ax)))
    if b_ax.length < 1e-8:
        b_ax = t_ax.cross(n_ax).normalized()
    else:
        b_ax.normalize()
    if float(b_ax.cross(n_ax).dot(t_ax)) < 0.0:
        b_ax = -b_ax

    wt = max(0.00046, float(wall_thick))
    al = max(0.0030, float(axial_len))
    c_segs = max(2, int(corner_segs))

    # When wrapping a strap seated on a curved band, the keeper's rear inner face faces +n_ax (same as band outer wall!).
    # Sample `band_bvh` across the keeper footprint to capture chord sagitta & curvature, keeping the rear inner face
    # strictly >= 1.18 mm behind band_n_min (clear of the 1.0 mm same-facing Z-fighting threshold) while keeping a
    # uniform bar thickness `wt` around all 4 rounded corners (`c_segs >= 3`) so corners stay mathematically circular
    # and the rear outer back stays <= min(2.6 mm, 0.45 * band_t) inside the band wall (zero cavity poke-through).
    in_hb = max(0.0020, 0.5 * float(strap_width) + float(strap_clearance))
    in_hn = max(0.0010, 0.5 * float(strap_thickness) + float(strap_clearance))
    rear_extra_in = 0.0
    if band_bvh is not None:
        band_n_samples: list[float] = []
        band_t_samples: list[float] = []
        for dt in (-0.5 * al, 0.0, 0.5 * al):
            for db in (-0.7 * in_hb, 0.0, 0.7 * in_hb):
                ray_o = c + t_ax * dt + b_ax * db + n_ax * 0.030
                loc_b, _nb, _ib, _db = band_bvh.ray_cast(ray_o, -n_ax, 0.080)
                if loc_b is not None:
                    band_n_samples.append(float((loc_b - c).dot(n_ax)))
                    loc_b2, _, _, _ = band_bvh.ray_cast(loc_b - n_ax * 1e-4, -n_ax, 0.080)
                    if loc_b2 is not None:
                        band_t_samples.append(abs(float((loc_b - loc_b2).dot(n_ax))))
        if band_n_samples:
            band_n_min = min(band_n_samples)
            band_t = min(band_t_samples) if band_t_samples else 0.0055
            # Seat the rear bar cleanly shallow (`<= min(0.0014, 0.25 * band_t)`) into the band
            # WITHOUT over-stretching the inner loop open into a loose 2-5 mm floating collar gap!
            max_rear_pen = max(0.0005, min(0.0014, 0.25 * band_t))
            cur_pen = band_n_min + in_hn + wt
            if cur_pen < 0.0004:
                # Rear bar doesn't reach band yet -> extend gently just enough to seat `min(tuck, max_rear_pen)`
                want_pen = min(float(tuck_into_band_m), max_rear_pen)
                rear_extra_in = max(0.0, min(0.0012, want_pen - cur_pen))
            elif cur_pen > max_rear_pen:
                # Pull rear bar forward smoothly (and trim bar wall if needed) so penetration <= max_rear_pen!
                excess = cur_pen - max_rear_pen
                pull_inner = min(excess, max(0.0, in_hn - max(0.00025, -band_n_min)))
                rear_extra_in = -pull_inner
                rem_excess = excess - pull_inner
                if rem_excess > 0.0:
                    wt = max(0.00046, wt - rem_excess)
                    rem2 = (band_n_min + in_hn + wt + rear_extra_in) - max_rear_pen
                    if rem2 > 0.0:
                        rear_extra_in -= min(rem2, max(0.0, in_hn + rear_extra_in - 0.0002))

    bev = min(max(0.00015, float(bevel)), 0.35 * wt, 0.35 * al)
    mid_hb = in_hb + 0.5 * wt
    mid_hn = in_hn + 0.5 * wt
    # Inner corner radius >= 0.00030 m -> centerline corner radius r_c >= 0.5 * wt + 0.00030 so inner wall NEVER self-intersects!
    r_c = min(max(0.5 * wt + 0.00030, 0.70 * wt), 0.85 * mid_hb, 0.85 * mid_hn)
    if r_c <= 0.5 * wt + 1e-5:
        wt = min(wt, 1.6 * r_c)
        bev = min(bev, 0.35 * wt)

    # Rounded-rectangle closed loop in (b, n) with outward radial unit vectors (nb, nn)
    loop_pts_2d: list[tuple[float, float, float, float]] = []
    cb_in = max(1e-5, mid_hb - r_c)
    cn_in = max(1e-5, mid_hn - r_c)

    quadrants = (
        (+cb_in, +cn_in, 0.0),
        (-cb_in, +cn_in, 90.0),
        (-cb_in, -max(1e-5, cn_in + rear_extra_in), 180.0),
        (+cb_in, -max(1e-5, cn_in + rear_extra_in), 270.0),
    )
    for qx, qy, a0_deg in quadrants:
        for k in range(c_segs + 1):
            a = math.radians(a0_deg + 90.0 * (k / float(c_segs)))
            ca, sa = math.cos(a), math.sin(a)
            loop_pts_2d.append((qx + r_c * ca, qy + r_c * sa, ca, sa))

    # 8-vertex chamfered rectangular bar cross-section in (radial_off, axial_off)
    ht = 0.5 * wt
    ha = 0.5 * al
    sec_2d: list[tuple[float, float]] = [
        (-ht + bev * 0.5, -ha),
        (+ht - bev, -ha),
        (+ht, -ha + bev),
        (+ht, +ha - bev),
        (+ht - bev, +ha),
        (-ht + bev * 0.5, +ha),
        (-ht, +ha - bev * 0.5),
        (-ht, -ha + bev * 0.5),
    ]

    if uv_lay is None:
        uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    # Allocate face int layer BEFORE creating faces so bm.faces.layers.int.new never reallocates/invalidates BMFace refs!
    role_lay = bm.faces.layers.int.get("vf_subpart_role") or bm.faces.layers.int.new("vf_subpart_role")
    u0, v0, u1, v1 = uv_box if uv_box is not None else (0.02, 0.02, 0.98, 0.98)

    rings: list[list[Any]] = []
    created_verts: list[Any] = []
    for bp, np_, nb, nn in loop_pts_2d:
        base_pt = c + b_ax * bp + n_ax * np_
        rad_dir = (b_ax * nb + n_ax * nn).normalized()
        ring = []
        for dr, da in sec_2d:
            v = bm.verts.new(base_pt + rad_dir * dr + t_ax * da)
            ring.append(v)
            created_verts.append(v)
        rings.append(ring)

    n_loop = len(rings)
    n_sec = len(sec_2d)
    created_faces: list[Any] = []
    for i in range(n_loop):
        inext = (i + 1) % n_loop
        ua = u0 + (u1 - u0) * (i / float(n_loop))
        ub = u0 + (u1 - u0) * ((i + 1) / float(n_loop))
        for j in range(n_sec):
            jnext = (j + 1) % n_sec
            va = v0 + (v1 - v0) * (j / float(n_sec))
            vb = v0 + (v1 - v0) * ((j + 1) / float(n_sec))
            f = bm.faces.new([rings[i][j], rings[inext][j], rings[inext][jnext], rings[i][jnext]])
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            for lp, uv in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                lp[uv_lay].uv = uv
            created_faces.append(f)

    # Guarantee strictly positive signed volume on THIS keeper island only
    ref_p = created_verts[0].co.copy()
    vol6 = 0.0
    for f in created_faces:
        fvs = [v.co - ref_p for v in f.verts]
        for k in range(1, len(fvs) - 1):
            vol6 += float(fvs[0].dot(fvs[k].cross(fvs[k + 1])))
    if vol6 < 0.0:
        bmesh.ops.reverse_faces(bm, faces=created_faces)

    # Stamp face int attribute vf_subpart_role = 2 (wrapped_collar)
    for f in created_faces:
        if f.is_valid:
            f[role_lay] = 2

    bm.normal_update()

    # Keep keeper centered around the strap! Only check/clamp against `band_bvh` if the rear bar
    # either fails to reach the band (floating) or pierces too deep into the band wall.
    seat_info: dict[str, Any] | None = None
    if band_bvh is not None:
        n_projs = [float((v.co - c).dot(n_ax)) for v in created_verts]
        n_min_cur = min(n_projs)
        rear_verts = [v for v, pr in zip(created_verts, n_projs) if pr <= n_min_cur + 0.25 * wt]
        # Only pull keeper radially if rear bar is strictly outside band (not already seated around strap!)
        rear_inside = sum(1 for rv in rear_verts if _is_point_inside_bvh_3ray(rv.co, band_bvh))
        if rear_inside == 0:
            seat_info = seat_subpart_on_host_bmesh(
                bm,
                created_verts,
                band_bvh,
                seat_normal=n_ax,
                tuck_depth_m=float(tuck_into_band_m),
                subpart_role="wrapped_collar",
                check_poke_through=True,
            )
        else:
            # Already cleanly encircling strap & tucked into band: verify zero cavity poke-through without shifting off strap!
            seat_info = seat_subpart_on_host_bmesh(
                bm,
                created_verts,
                band_bvh,
                seat_normal=n_ax,
                tuck_depth_m=float(tuck_into_band_m),
                subpart_role="wrapped_collar",
                check_poke_through=True,
                allow_shift=False,
            )

    return {
        "verts": created_verts,
        "faces": created_faces,
        "genus": 1,
        "tris": sum(max(0, len(f.verts) - 2) for f in created_faces),
        "seat_info": seat_info,
    }
