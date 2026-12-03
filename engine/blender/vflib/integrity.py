"""Hard BVH Shell-Integrity, Socket-Contact & Signed-Volume Normal Gates (`vflib.integrity`).

Prevents shell poke-throughs, floating parts, and inverted normals on concave/forked closed manifolds.
"""
from __future__ import annotations

import math

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

from . import core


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

def verify_quad_flow(ob, angle_limit_deg=45.0, min_quad_ratio=0.75):
    """Measure clean `Alt+J` quad recovery, SubD readiness, and `UNSUBDIV` safety on `ob`."""
    import bmesh
    import math
    if ob is None or ob.type != "MESH" or ob.data is None:
        return {"ok": False, "error": "invalid mesh object"}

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
        total = len(bm.faces)
        quads = sum(1 for f in bm.faces if len(f.verts) == 4)
        tris = sum(1 for f in bm.faces if len(f.verts) == 3)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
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
        return {
            "ok": ratio >= min_quad_ratio and eval_polys > 0,
            "object": ob.name,
            "total_faces": total,
            "quads": quads,
            "tris": tris,
            "ngons": ngons,
            "quad_ratio": round(ratio, 4),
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
        if dg is None:
            dg = bpy.context.evaluated_depsgraph_get()
        bm.from_object(ob, dg)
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
        "sign", "light", "bulb", "glazing", "curtain", "mechanics",
    )

    door_objs: list[bpy.types.Object] = []
    frame_objs: list[bpy.types.Object] = []
    for ob in meshes:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        low = ob.name.lower()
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
    finally:
        for bm, _ in wall_bms.values():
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
            # un-rigged/detached meshes matching `vf_bay_door_id` / name prefix so missing modifiers are caught!)
            assoc_meshes: list[bpy.types.Object] = []
            seen_assoc: set[bpy.types.Object] = set()
            for o in scene_meshes:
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
        finally:
            for bm, _ in extra_bms.values():
                bm.free()
    finally:
        for bm, _ in ext_bms.values():
            bm.free()
        for bm, _ in int_bms.values():
            bm.free()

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


def _compute_mesh_detail_metrics(bm: bmesh.types.BMesh) -> dict:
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
            "f_ortho_obb": 0.0,
            "islands": 0,
            "intra_mesh_spread": 1.0,
        }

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
    _, isls = _connected_islands_data(bm)
    n_isl = len(isls)
    intra_spread = 1.0
    if n_isl >= 2:
        subst_rhos = []
        max_isl_tris = 0
        for isl in isls:
            if not isl["faces"]:
                continue
            i_tris = sum(max(0, len(bm.faces[fi].verts) - 2) for fi in isl["faces"])
            i_area = float(sum(areas[fi] for fi in isl["faces"]))
            if i_area >= 0.08:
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
) -> dict:
    """Audit asset/scene detail consistency against `vflib.detail` tier thresholds.

    Computes per-object `area_m2`, scale-normalized density `rho_norm = tris / (area_m2 ** 0.75)`,
    length-weighted razor-edge ratio `R_razor` (`theta > 65 deg`), effective curved-loop segment
    count `N_eff`, rotation-invariant PCA/OBB boxiness `f_ortho_obb`, cross-asset cohesion spread
    (`P90 / P10`), and intra-mesh island density mixing (`> 15x`).

    Returns a structured dict containing `"enabled"`, `"tier"`, `"errors"`, `"warnings"`,
    `"spread_p90_p10"`, `"pool_count"`, `"class_counts"`, and per-object `"objects"` metrics.
    """
    import numpy as np
    from . import detail as vf_detail

    spec = vf_detail.resolve_detail_tier(detail_tier, overrides=detail_overrides, high_poly=high_poly)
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
    # (prevents false-failing simple untagged 1-2 mesh test primitives, fish, or boat hulls while
    # strictly enforcing ALL detail gates on multi-prop/building scenes and explicitly tagged assets!)
    has_arch = any(c in ("arch_shell", "site_ground", "glazing") for c in obj_class.values())
    cohesion_classes = ("hero_prop", "furniture", "cad_hardware")
    prop_obj_count = sum(1 for c in obj_class.values() if c in cohesion_classes)
    enforce_per_object = bool(has_arch or prop_obj_count >= 3 or has_explicit_class)

    # Cache metrics by `(mesh_ptr, rounded_scale)` so linked instances stay blazing fast!
    proto_cache: dict[tuple, dict] = {}
    per_obj: dict[str, dict] = {}
    errors: list[str] = []
    warnings: list[str] = []

    # Track unique prototypes for cross-asset cohesion P90/P10 spread so 20 linked chairs
    # don't drown out an outlier CAD bollard!
    cohesion_pool: list[tuple[str, float]] = []
    seen_cohesion_proto: set[tuple] = set()
    reported_proto_errs: set[tuple] = set()

    for ob in meshes:
        cls = obj_class[ob.name]
        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        s = ob.scale
        pkey = (me_ptr, round(float(s.x), 4), round(float(s.y), 4), round(float(s.z), 4)) if (me_ptr and not ob.modifiers) else None

        cached = proto_cache.get(pkey) if pkey is not None else None
        if cached is not None:
            metrics = dict(cached)
        else:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            try:
                metrics = _compute_mesh_detail_metrics(bm)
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
        eff_max_razor = float(spec.max_razor_ratio)
        eff_max_box = float(spec.max_boxiness_ortho)

        if isinstance(ov, (int, float)) and ov > 0:
            # Category override supplied as segment count (e.g. `{"hero_prop": 32}`)
            ratio = float(ov) / max(float(spec.hero_segs), 1.0)
            eff_min_n_eff = max(8, int(round(spec.min_n_eff * ratio)))
            eff_hero_rho_min = float(spec.hero_rho_min) * (ratio ** 1.15)
        elif isinstance(ov, dict):
            eff_hero_rho_min = float(ov.get("hero_rho_min", eff_hero_rho_min))
            eff_cad_rho_max = float(ov.get("cad_rho_max", eff_cad_rho_max))
            eff_cad_max_tris = int(ov.get("cad_max_tris_per_prop", eff_cad_max_tris))
            eff_min_n_eff = int(ov.get("min_n_eff", eff_min_n_eff))
            eff_max_razor = float(ov.get("max_razor_ratio", eff_max_razor))
            eff_max_box = float(ov.get("max_boxiness_ortho", eff_max_box))

        # Deduplicate error spam across identical linked instances (report once per mesh prototype)
        err_key_base = pkey if pkey is not None else ob.name

        # Collect into cross-asset cohesion pool (unique prototypes in hero_prop/furniture/cad_hardware)
        if cls in cohesion_classes:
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
