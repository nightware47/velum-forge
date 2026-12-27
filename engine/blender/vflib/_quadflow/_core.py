"""Core BMesh finalization, instancing, UV clamping & sibling-import guards (`vflib._quadflow._core`)."""
from __future__ import annotations

import importlib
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


def _import_vflib_sibling(name: str) -> Any:
    """Resolve a sibling `vflib.<name>` module safely across Blender, `_vf_stub_pkg`, and standalone loads."""
    pkg = __package__ or ""
    parent_pkg = pkg.rpartition(".")[0]
    if parent_pkg and not parent_pkg.startswith("_vf_standalone_"):
        try:
            return importlib.import_module(f"{parent_pkg}.{name}")
        except ImportError:
            pass
    if bpy is not None:
        vflib_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        blender_dir = os.path.dirname(vflib_dir)
        if blender_dir not in sys.path:
            sys.path.insert(0, blender_dir)
        try:
            return importlib.import_module(f"vflib.{name}")
        except ImportError:
            pass
    return None


core = _import_vflib_sibling("core") if bpy is not None else None
detail = _import_vflib_sibling("detail") if bpy is not None else None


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
                   scale=(1.0, 1.0, 1.0), asset_set=None, instanced=True,
                   source_ob=None, apply_shading_stack=True, split_angle_deg=35.0):
    """Create a linked Object referencing `mesh_data` with transform, `vf_asset_set`, & v3.3 shading modifiers."""
    ob = bpy.data.objects.new(name, mesh_data)
    ob.location = Vector(loc)
    ob.rotation_euler = Vector(rot)
    ob.scale = Vector(scale)
    if instanced:
        ob["vf_instanced"] = True
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    col.objects.link(ob)
    geo_mod = _import_vflib_sibling("geo")
    if geo_mod is not None:
        if source_ob is not None:
            geo_mod.copy_shading_modifiers(source_ob, ob)
        elif apply_shading_stack and mesh_data is not None and len(mesh_data.polygons) > 0:
            geo_mod.apply_smooth_rounded_shading(ob, split_angle_deg=float(split_angle_deg), clear_sharp=False)
    return ob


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
                       triangulate=True, weld_tol=0.0, preserve_uvs=False, allow_sharp_edges=False,
                       pack_existing_uvs=False):
    """Convert `bm` into a standalone `bpy.types.Mesh` with outward normals, clean UVs & ZERO stamped `sharp_edge` (v3.3)."""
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
        if len(mesh.polygons) > 0:
            mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        if allow_sharp_edges and sharp_angle is not None:
            try:
                mesh.set_sharp_from_angle(angle=math.radians(sharp_angle))
            except AttributeError:
                pass
        else:
            # Velum Forge v3.3: strip ALL stamped sharp_edge marks; objects use EDGE_SPLIT -> WEIGHTED_NORMAL!
            try:
                sa = mesh.attributes.get("sharp_edge")
                if sa is not None:
                    mesh.attributes.remove(sa)
            except Exception:
                pass
    else:
        if len(mesh.polygons) > 0:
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
        if pack_existing_uvs and len(mesh.polygons) > 0:
            tmp_ob = bpy.data.objects.new(f"__vf_uvp_{name}", mesh)
            bpy.context.scene.collection.objects.link(tmp_ob)
            try:
                core.ensure_object_mode()
                for o in bpy.context.view_layer.objects:
                    o.select_set(False)
                tmp_ob.select_set(True)
                bpy.context.view_layer.objects.active = tmp_ob
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.select_all(action="SELECT")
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
    mesh.update()
    return mesh


def finalize_part(bm, name, col, mats=None, *, smooth=True, sharp_angle=35.0, auto_uv=True,
                  triangulate=True, weld_tol=0.0, asset_set=None, preserve_uvs=False,
                  zone_meta=None, allow_sharp_edges=False, use_modifier_stack=True,
                  pack_existing_uvs=False):
    """Finalize `bm` into an Object linked into `col` at origin with `vf_asset_set`, zones & v3.3 shading stack."""
    mesh = finalize_mesh_data(
        bm, name, mats=mats, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, triangulate=triangulate, weld_tol=weld_tol,
        preserve_uvs=preserve_uvs, allow_sharp_edges=allow_sharp_edges,
        pack_existing_uvs=pack_existing_uvs,
    )
    ob = bpy.data.objects.new(name, mesh)
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    if zone_meta is not None:
        from .zones import apply_zone_metadata
        apply_zone_metadata(ob, zone_meta)
    col.objects.link(ob)
    if smooth and use_modifier_stack and not allow_sharp_edges and sharp_angle is not None:
        geo_mod = _import_vflib_sibling("geo")
        if geo_mod is not None:
            geo_mod.apply_smooth_rounded_shading(ob, split_angle_deg=float(sharp_angle))
    return ob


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
