"""Structured quad-flow geometry, linked instancing, botanical de-confliction & safe grounding."""
from __future__ import annotations

import math
import os
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

from . import core, detail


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
            created.append(bm.faces.new(list(reversed(ring0))))
        if r1 > 1e-6:
            created.append(bm.faces.new(ring1))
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

    # 1. Seamless circular bentwood seat frame ring + recessed inner under-seat support hoop (4 mm clear below outer hoop!)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT), R_SEAT, 0.017, major_segs=s_major, minor_segs=s_tube, mat_idx=mat_frame)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT - 0.032), R_SEAT - 0.016, 0.011, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_frame)

    # 2. Smooth domed woven rattan seat cushion nested cleanly INSIDE the seat hoop (r=0.201 embeds 6 mm into hoop!)
    seat_prof = [(0.0, -0.016), (0.095, -0.016), (0.194, -0.016), (0.201, -0.006), (0.201, 0.004)]
    for k in range(1, 9):
        frac = k / 8.0
        r_k = 0.201 * math.cos(frac * math.pi * 0.48)
        z_k = 0.004 + 0.022 * math.sin(frac * math.pi * 0.50)
        seat_prof.append((max(0.006, r_k), z_k))
    seat_prof.append((0.0, 0.0265))
    add_revolved_profile(b2, seat_prof, segs=s_major, center=(0.0, 0.0, Z_SEAT), mat_idx=mat_weave, cap_poles=False)

    # 3. Seamless circular under-seat stretcher ring (`R_RING=0.205`, outer wall `0.216`) overlapping all 4 legs
    add_torus_ring(b2, (0.0, 0.0, Z_RING), 0.205, 0.011, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_frame)

    # 4. Flared curved front bentwood legs: flush brass glides at z=0.000, curving cleanly INTO seat hoop centerline!
    #    At seat level: hypot(0.155, 0.145) = 0.2122 == R_SEAT -> ZERO air gap, ZERO flat top stub!
    for sx in (-1.0, 1.0):
        add_cylinder(b2, (sx * 0.175, 0.168, 0.000), (sx * 0.175, 0.168, 0.009), 0.0180, 0.0175, segs=s_tube, mat_idx=mat_brass)
        add_cylinder(b2, (sx * 0.174, 0.167, 0.006), (sx * 0.171, 0.163, 0.042), 0.0150, 0.0156, segs=s_tube, mat_idx=mat_brass)
        f_leg = [
            (sx * 0.172, 0.164, 0.036),
            (sx * 0.160, 0.150, Z_RING),
            (sx * 0.157, 0.146, Z_SEAT - 0.055),
            (sx * 0.155, 0.145, Z_SEAT),
        ]
        add_spline_tube(b2, f_leg, [0.0135, 0.0140, 0.0142, 0.0132], segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        add_revolved_ring(b2, (sx * 0.160, 0.150, Z_RING), r_inner=0.008, r_outer=0.0188, height=0.026, segs=s_tube, bevel=0.0045, bevel_segments=b_segs, mat_idx=mat_frame)

    # 5. Continuous sweeping outer bentwood rear-legs + horseshoe backrest arch passing EXACTLY through R_SEAT!
    outer_hoop = [
        (-0.172, -0.164, 0.036),
        (-0.160, -0.150, Z_RING),
        (-0.155, -0.145, Z_SEAT),
        (-0.184, -0.194, 0.675),
        (-0.164, -0.224, 0.805),
        (-0.102, -0.240, 0.880),
        (0.000, -0.246, 0.904),
        (0.102, -0.240, 0.880),
        (0.164, -0.224, 0.805),
        (0.184, -0.194, 0.675),
        (0.155, -0.145, Z_SEAT),
        (0.160, -0.150, Z_RING),
        (0.172, -0.164, 0.036),
    ]
    add_spline_tube(b2, outer_hoop, 0.0142, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for sx in (-1.0, 1.0):
        add_cylinder(b2, (sx * 0.175, -0.168, 0.000), (sx * 0.175, -0.168, 0.009), 0.0180, 0.0175, segs=s_tube, mat_idx=mat_brass)
        add_cylinder(b2, (sx * 0.174, -0.167, 0.006), (sx * 0.171, -0.163, 0.042), 0.0150, 0.0156, segs=s_tube, mat_idx=mat_brass)
        add_revolved_ring(b2, (sx * 0.160, -0.150, Z_RING), r_inner=0.008, r_outer=0.0188, height=0.026, segs=s_tube, bevel=0.0045, bevel_segments=b_segs, mat_idx=mat_frame)

    # 6. Parametrically locked inner bentwood arch + lower cross-rail + tie-dowels + 360°-locked woven backrest shell
    Z_BACK_BOT = 0.540

    def _back_arch_xy(u):
        ang = math.pi * 0.5 * (1.0 - u)
        lx = 0.148 * math.cos(ang)
        lz = 0.635 + 0.213 * math.sin(ang)
        t_h = max(0.0, min(1.0, (lz - Z_SEAT) / (0.848 - Z_SEAT)))
        ly = -0.152 - 0.084 * (t_h ** 0.90) - 0.014 * (1.0 - u * u)
        return lx, ly, lz

    inner_pts = [(-0.148, -0.152, Z_SEAT), (-0.148, -0.172, Z_BACK_BOT)]
    for k in range(13):
        u_k = -1.0 + 2.0 * (k / 12.0)
        inner_pts.append(_back_arch_xy(u_k))
    inner_pts.extend([(0.148, -0.172, Z_BACK_BOT), (0.148, -0.152, Z_SEAT)])
    add_spline_tube(b2, inner_pts, 0.0118, segs=s_tube, substeps=max(2, substeps - 1), mat_idx=mat_frame)

    rail_pts = [
        (0.148 * u, -0.172 - 0.014 * (1.0 - u * u), Z_BACK_BOT)
        for u in (-1.0, -0.6, -0.2, 0.2, 0.6, 1.0)
    ]
    add_spline_tube(b2, rail_pts, 0.0110, segs=s_tube, substeps=max(2, substeps - 1), mat_idx=mat_frame)

    for sx in (-1.0, 1.0):
        add_cylinder(b2, (sx * 0.180, -0.194, 0.675), (sx * 0.150, -0.194, 0.675), 0.008, 0.008, segs=max(6, s_tube // 2), mat_idx=mat_frame)

    nu, nv = max(8, s_hero), max(4, s_hero // 4)
    vt_g, vb_g = [], []
    for iu in range(nu + 1):
        u = -1.0 + 2.0 * (iu / nu)
        top_x, top_y, top_z = _back_arch_xy(u)
        bot_x = 0.148 * u
        bot_y = -0.172 - 0.014 * (1.0 - u * u)
        bot_z = Z_BACK_BOT
        row_t, row_b = [], []
        for iv in range(nv + 1):
            v = iv / nv
            lx = bot_x * (1.0 - v) + top_x * v
            lz = bot_z * (1.0 - v) + top_z * v
            ly = bot_y * (1.0 - v) + top_y * v - 0.006 * math.sin(math.pi * v) * (1.0 - u * u)
            row_t.append(b2.verts.new((lx, ly + 0.0065, lz)))
            row_b.append(b2.verts.new((lx, ly - 0.0065, lz)))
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

    # 1. Turned cast-iron Victorian pedestal column (top embeds 4 mm inside marble underside -> zero coplanar face!)
    ped_prof = [
        (0.0, 0.024 * dz), (0.012, 0.024 * dz), (0.048, 0.024 * dz), (0.088, 0.028 * dz),
        (0.098, 0.048 * dz), (0.094, 0.082 * dz), (0.072, 0.118 * dz), (0.050, 0.145 * dz),
        (0.056, 0.162 * dz), (0.044, 0.180 * dz), (0.036, 0.205 * dz), (0.035, 0.345 * dz),
        (0.042, 0.365 * dz), (0.048, 0.382 * dz), (0.042, 0.398 * dz), (0.033, 0.418 * dz),
        (0.031, 0.565 * dz), (0.038, 0.595 * dz), (0.056, 0.635 * dz), (0.082, 0.675 * dz),
        (0.104, 0.698 * dz), (0.104, 0.720 * dz), (0.058, 0.720 * dz), (0.014, 0.720 * dz), (0.0, 0.720 * dz),
    ]
    add_revolved_profile(b2, ped_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_iron, cap_poles=False)

    # 2. 4 sweeping curved S-scroll legs + flush floor pads at Z = 0.000 + knee finials
    foot_prof = [
        (0.0, 0.000), (0.012, 0.000), (0.024, 0.000), (0.032, 0.000), (0.032, 0.012),
        (0.029, 0.024), (0.022, 0.030), (0.010, 0.031), (0.0, 0.031),
    ]
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        ca, sa = math.cos(ang), math.sin(ang)
        leg_pts = [
            (0.052 * ca, 0.052 * sa, 0.132 * dz),
            (0.118 * ca, 0.118 * sa, 0.148 * dz),
            (0.198 * ca, 0.198 * sa, 0.098 * dz),
            (0.278 * ca, 0.278 * sa, 0.024),
        ]
        add_spline_tube(b2, leg_pts, [0.020, 0.0175, 0.0155, 0.014], segs=s_tube, substeps=substeps, mat_idx=mat_iron)
        add_revolved_profile(b2, foot_prof, segs=s_tube, center=(0.285 * ca, 0.285 * sa, 0.0), mat_idx=mat_iron, cap_poles=False)
        add_quad_sphere(b2, (0.125 * ca, 0.125 * sa, 0.168 * dz), radius=0.020, segs=s_tube, rings=max(8, s_tube // 2), mat_idx=mat_iron)

    # 3. 4 radial under-table spider mounting arms (embed 4 mm into marble underside -> zero coplanar back-to-back!)
    for k in range(4):
        ang_s = k * (math.pi * 0.5)
        cs, ss = math.cos(ang_s), math.sin(ang_s)
        add_quad_grid_box(
            b2, (0.150 * dr * cs, 0.150 * dr * ss, 0.708 * dz), (0.180 * dr, 0.036, 0.016),
            segs=(6, 2, 2), radius=0.003, mat_idx=mat_iron, rot_euler=(0.0, 0.0, ang_s),
        )

    # 4. Concentric quad-ring Carrara marble slab (`z_top == height`)
    marble_prof = [
        (0.0, 0.7120 * dz), (0.025 * dr, 0.7120 * dz), (0.115 * dr, 0.7120 * dz), (0.215 * dr, 0.7120 * dz),
        (0.312 * dr, 0.7120 * dz), (r_top, 0.7150 * dz), (r_top + 0.001, 0.7385 * dz), (r_top - 0.004, height),
        (0.260 * dr, height), (0.195 * dr, height), (0.130 * dr, height), (0.065 * dr, height),
        (0.018 * dr, height), (0.0, height),
    ]
    add_revolved_profile(b2, marble_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_marble, cap_poles=False)

    # 5. Zero-pole all-quad stepped brass gallery edge rim wrapping the marble perimeter
    r_in = r_top - 0.003
    rim_prof = [
        (r_in, 0.7085 * dz), (r_in + 0.013, 0.7085 * dz), (r_in + 0.019, 0.7130 * dz), (r_in + 0.0205, 0.7220 * dz),
        (r_in + 0.018, 0.7265 * dz), (r_in + 0.0205, 0.7310 * dz), (r_in + 0.0195, 0.7405 * dz), (r_in + 0.015, 0.7448 * dz),
        (r_in + 0.008, 0.7452 * dz), (r_in + 0.002, 0.7425 * dz), (r_in + 0.001, 0.7380 * dz), (r_in + 0.001, 0.7140 * dz),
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
            f0 = bm.faces.new(list(reversed(rings[0])))
            f0.material_index = mat_idx
            cap_faces.append(f0)
        if rlist[-1] > 1e-6:
            f1 = bm.faces.new(rings[-1])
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
