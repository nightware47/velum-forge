"""Shared BVH, BMesh, island, glass & geometry helpers (`vflib._integrity._common`)."""
from __future__ import annotations

import importlib
import json
import math
import os
import sys
from typing import Any

try:
    import bmesh
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ImportError:  # Pure-Python import / test inspection outside Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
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


_ORGANIC_SURFACE_SUBSTRS = (
    "pistolgrip", "foregrip", "buttpad", "cushion", "pillow", "sofa",
    "upholster", "fabric", "cloth", "foliage", "canopy", "frond",
    "terrain", "boulder", "creature", "animal", "pastry", "character", "human",
)


_ORGANIC_SURFACE_EXACT_TOKENS = {
    "grip", "cheek", "leaf", "leaves", "bark", "trunk", "branch", "palm",
    "bush", "hedge", "shrub", "flower", "vine", "grass", "moss", "rock",
    "fish", "fin", "fruit", "bread", "head", "hair", "hand", "hands",
}


_NATURE_CLOTH_ORGANIC_SUBSTRS = (
    "foliage", "canopy", "frond", "terrain", "boulder", "creature", "animal",
    "pastry", "character", "human", "fabric", "cloth", "curtain", "awning_fabric",
    "stone_mesh",
)


_NATURE_CLOTH_ORGANIC_EXACT_TOKENS = {
    "leaf", "leaves", "bark", "trunk", "branch", "palm", "bush", "hedge",
    "shrub", "flower", "vine", "grass", "moss", "rock", "fish", "fin",
    "fruit", "bread", "head", "hair", "fur", "feather", "hand", "hands",
}


def _is_exempt_organic_nature_or_cloth(ob) -> bool:
    """Return True for organic nature/foliage/cloth/terrain/creature meshes (exempt from
    rigid intra-mesh clipping and hollow-shell rim audits) WITHOUT exempting solid polymer
    ergonomic hardware such as PistolGrip, Foregrip, or Buttpad."""
    if ob is None:
        return False
    if any(
        getattr(md, "type", "") in ("CLOTH", "SOFT_BODY")
        for md in (getattr(ob, "modifiers", None) or ())
    ):
        return True
    stype = str(ob.get("vf_surface_type") or "").strip().lower()
    if stype == "rigid_hard_surface":
        return False
    if any(
        bool(ob.get(k))
        for k in ("vf_organic", "vf_botanic", "vf_foliage", "vf_terrain", "vf_cloth")
    ):
        return True
    mat_cls = str(ob.get("vf_material_class") or "").strip().lower()
    if mat_cls in ("organic", "fabric", "cloth"):
        return True
    nm = str(getattr(ob, "name", "") or "")
    low = nm.lower()
    if any(tok in low for tok in _NATURE_CLOTH_ORGANIC_SUBSTRS):
        return True
    toks = _split_identifier_tokens(nm)
    return bool(toks & _NATURE_CLOTH_ORGANIC_EXACT_TOKENS)


def _split_identifier_tokens(name: str) -> set[str]:
    """Split CamelCase / snake_case / hyphenated names into lowercase tokens (pure-Python safe)."""
    import re
    if not name:
        return set()
    # Split CamelCase boundaries (e.g. PistolGrip -> Pistol Grip, Handguard -> Handguard)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    return {t.lower() for t in re.split(r"[^A-Za-z0-9]+", spaced) if t}


def _is_organic_or_deforming_surface(ob) -> bool:
    """Return True if `ob` is an organic, deforming, or SubD surface requiring strict all-quad flow."""
    if ob is None:
        return False
    if any(
        getattr(md, "type", "") in ("ARMATURE", "SUBSURF", "MULTIRES", "CLOTH", "SOFT_BODY")
        for md in (getattr(ob, "modifiers", None) or ())
    ):
        return True
    stype = str(ob.get("vf_surface_type") or "").strip().lower()
    if stype == "rigid_hard_surface":
        return False
    if stype in ("organic", "deforming", "subd", "soft"):
        return True
    if any(
        bool(ob.get(k))
        for k in ("vf_organic", "vf_botanic", "vf_foliage", "vf_terrain", "vf_cloth", "vf_subd_mesh")
    ):
        return True
    mat_cls = str(ob.get("vf_material_class") or "").strip().lower()
    if mat_cls in ("rubber_pad", "organic", "fabric", "cloth"):
        return True
    nm = str(getattr(ob, "name", "") or "")
    low = nm.lower()
    if any(tok in low for tok in _ORGANIC_SURFACE_SUBSTRS):
        return True
    toks = _split_identifier_tokens(nm)
    return bool(toks & _ORGANIC_SURFACE_EXACT_TOKENS)


def _is_glass_or_neon_or_helper(ob) -> bool:
    if ob is None:
        return True
    nm = str(getattr(ob, "name", "") or "")
    if nm.startswith("VF_") or nm.startswith("Ref_"):
        return True
    sc_role = str(ob.get("sc_role") or "").strip().lower()
    return sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb"))


def _is_cad_brep_mesh(ob) -> bool:
    """True ONLY for Delaunay B-Rep CAD imports (`vf_cad_brep == True`).
    NEVER skips quad-authored parts stamped with `vf_cad_source == True`!
    """
    return bool(ob is not None and ob.get("vf_cad_brep"))


def _tri_metrics_bm(f) -> tuple[float, float, float, list[float], float]:
    """Return `(min_angle_deg, max_angle_deg, aspect, adj_dihedrals_deg, area)` for a BMesh triangle."""
    area = float(f.calc_area())
    e_lens = [float(e.calc_length()) for e in f.edges]
    max_e = max(e_lens) if e_lens else 0.0
    if max_e <= 1e-12 or area <= 1e-12:
        aspect = 1e9
    else:
        alt = 2.0 * area / max_e
        aspect = max_e / max(alt, 1e-12)
    vs = [v.co for v in f.verts]
    min_ang = 180.0
    max_ang = 0.0
    for idx in range(3):
        a = vs[(idx + 1) % 3] - vs[idx]
        b = vs[(idx + 2) % 3] - vs[idx]
        la, lb = a.length, b.length
        if la > 1e-9 and lb > 1e-9:
            cval = max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))
            ang = math.degrees(math.acos(cval))
            if ang < min_ang:
                min_ang = ang
            if ang > max_ang:
                max_ang = ang
    adj_dihs = [
        math.degrees(float(e.calc_face_angle(0.0)))
        for e in f.edges
        if len(e.link_faces) == 2
    ]
    return min_ang, max_ang, aspect, adj_dihs, area


_SHADING_ONLY_MOD_TYPES = frozenset({"EDGE_SPLIT", "WEIGHTED_NORMAL"})


def _world_bmesh(ob: bpy.types.Object, dg=None, evaluated: bool = True, *, include_edge_split: bool = False) -> bmesh.types.BMesh:
    """Create a world-space BMesh for `ob` (caller must call `.free()`).

    Velum Forge v3.3: shading-only `EDGE_SPLIT` / `WEIGHTED_NORMAL` modifiers are ignored during
    topological/watertightness/island queries (`include_edge_split=False`) so non-destructive
    `VF_EdgeSplit` shading never triggers false `boundary_edges`, `duplicate_verts`, or fragmented
    islands, while geometry modifiers (`BEVEL`, `SOLIDIFY`, `MIRROR`, `ARMATURE`, `SUBSURF`) still evaluate!
    """
    bm = bmesh.new()
    if evaluated:
        active_mods = [m for m in (getattr(ob, "modifiers", None) or ()) if getattr(m, "show_viewport", True)]
        if not active_mods or (
            not include_edge_split and all(m.type in _SHADING_ONLY_MOD_TYPES for m in active_mods)
        ):
            bm.from_mesh(ob.data)
        else:
            muted_es = []
            if not include_edge_split:
                for m in active_mods:
                    if m.type == "EDGE_SPLIT":
                        muted_es.append((m, bool(m.show_viewport)))
                        m.show_viewport = False
            try:
                if muted_es or dg is None:
                    bpy.context.view_layer.update()
                    dg_use = bpy.context.evaluated_depsgraph_get()
                else:
                    dg_use = dg
                bm.from_object(ob, dg_use)
            except (RuntimeError, ValueError):
                bm.from_mesh(ob.data)
            finally:
                for m, prev in muted_es:
                    m.show_viewport = prev
                if muted_es:
                    bpy.context.view_layer.update()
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


def _parse_points_2d_prop(raw) -> list:
    """Parse a JSON list (or sequence) of `[x, y]` or `[x, y, z]` points into 2D `(x, y)` tuples."""
    import json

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
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                try:
                    out.append((float(pt[0]), float(pt[1])))
                except Exception:
                    continue
    return out


def _is_glass_material(mat) -> bool:
    """Return True if Blender material `mat` represents architectural glass/glazing."""
    if mat is None:
        return False
    low = mat.name.lower()
    if any(ex in low for ex in ("frame", "mullion", "anodiz", "metal", "alum", "steel", "stucco", "concrete", "wood")):
        return False
    if "glass" in low or "glazing" in low:
        return True
    if mat.use_nodes and mat.node_tree is not None:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                tr = node.inputs.get("Transmission Weight") or node.inputs.get("Transmission")
                if tr is not None and not tr.is_linked and float(tr.default_value) > 0.30:
                    return True
                al = node.inputs.get("Alpha")
                if al is not None and not al.is_linked and float(al.default_value) < 0.75:
                    return True
    return False


def _is_glass_face(ob: bpy.types.Object, f) -> bool:
    if str(ob.get("sc_role") or "").strip().lower() == "glass":
        return True
    mi = f.material_index
    if 0 <= mi < len(ob.material_slots):
        return _is_glass_material(ob.material_slots[mi].material)
    return False


def _is_glass_island(ob: bpy.types.Object, bm: bmesh.types.BMesh, isl: dict) -> bool:
    if str(ob.get("sc_role") or "").strip().lower() == "glass":
        return True
    faces = isl.get("faces") or []
    if not faces:
        return False
    n_glass = sum(1 for fi in faces if _is_glass_face(ob, bm.faces[fi]))
    return (n_glass / len(faces)) >= 0.50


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


def _is_point_strictly_inside_bvh(pt, bvh_target) -> bool:
    """Exact 3-ray parity test returning True iff `pt` lies strictly inside a closed solid BVH."""
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )
    inside_votes = 0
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
            inside_votes += 1
    return inside_votes >= 2


def _edge_dihedral_deg(e) -> float:
    if len(e.link_faces) != 2:
        return 180.0
    n0 = e.link_faces[0].normal
    n1 = e.link_faces[1].normal
    if n0.length < 1e-8 or n1.length < 1e-8:
        return 0.0
    dot = max(-1.0, min(1.0, float(n0.dot(n1))))
    return math.degrees(math.acos(dot))


def _edge_uv_continuous(e, uv_layer, tol: float = 1e-3) -> bool:
    if uv_layer is None or len(e.link_faces) != 2:
        return True
    f0, f1 = e.link_faces[0], e.link_faces[1]
    for v in e.verts:
        l0 = next((lp for lp in f0.loops if lp.vert == v), None)
        l1 = next((lp for lp in f1.loops if lp.vert == v), None)
        if l0 is None or l1 is None:
            continue
        if (l0[uv_layer].uv - l1[uv_layer].uv).length > tol:
            return False
    return True


def _ortho_basis_for_plane(n_h):
    """Return an orthonormal 2D basis `(u_h, v_h)` in the plane perpendicular to unit normal `n_h`."""
    if abs(n_h.x) >= 0.99:
        u_h = Vector((0.0, 1.0, 0.0))
        v_h = Vector((0.0, 0.0, 1.0))
    elif abs(n_h.y) >= 0.99:
        u_h = Vector((1.0, 0.0, 0.0))
        v_h = Vector((0.0, 0.0, 1.0))
    elif abs(n_h.z) >= 0.99:
        u_h = Vector((1.0, 0.0, 0.0))
        v_h = Vector((0.0, 1.0, 0.0))
    else:
        ref = Vector((0.0, 0.0, 1.0)) if abs(n_h.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        u_h = ref.cross(n_h).normalized()
        v_h = n_h.cross(u_h).normalized()
    return u_h, v_h


def _poly_area_2d(poly: list[tuple[float, float]]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    a2 = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a2 += x0 * y1 - x1 * y0
    return 0.5 * abs(a2)


def _clip_poly_2d(
    subject: list[tuple[float, float]],
    clip: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman 2D convex polygon clipping (`clip` must be CCW)."""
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
        s_in = (ex * (sy - ay) - ey * (sx - ax)) >= -1e-12
        for px, py in inp:
            p_in = (ex * (py - ay) - ey * (px - ax)) >= -1e-12
            if p_in:
                if not s_in:
                    dx, dy = px - sx, py - sy
                    denom = ex * dy - ey * dx
                    if abs(denom) > 1e-15:
                        t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                        out.append((sx + t * dx, sy + t * dy))
                out.append((px, py))
            elif s_in:
                dx, dy = px - sx, py - sy
                denom = ex * dy - ey * dx
                if abs(denom) > 1e-15:
                    t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                    out.append((sx + t * dx, sy + t * dy))
            sx, sy, s_in = px, py, p_in
    return out


def _faces_2d_overlap_ratio(f0, f1) -> float:
    """Return `overlap_area / min(area0, area1)` of two BMesh faces projected onto `f0.normal`'s plane."""
    n0 = f0.normal
    if n0.length < 1e-8:
        return 0.0
    u_h, v_h = _ortho_basis_for_plane(n0.normalized())
    p0 = [(float(v.co.dot(u_h)), float(v.co.dot(v_h))) for v in f0.verts]
    p1 = [(float(v.co.dot(u_h)), float(v.co.dot(v_h))) for v in f1.verts]
    if len(p0) < 3 or len(p1) < 3:
        return 0.0

    # Fast 2D AABB reject
    if (
        max(x for x, _ in p0) < min(x for x, _ in p1) - 1e-9
        or max(x for x, _ in p1) < min(x for x, _ in p0) - 1e-9
        or max(y for _, y in p0) < min(y for _, y in p1) - 1e-9
        or max(y for _, y in p1) < min(y for _, y in p0) - 1e-9
    ):
        return 0.0

    a0 = _poly_area_2d(p0)
    a1 = _poly_area_2d(p1)
    min_a = min(a0, a1)
    if min_a < 1e-11:
        return 0.0

    def _fan_tris(poly: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
        tris = []
        for k in range(1, len(poly) - 1):
            t = [poly[0], poly[k], poly[k + 1]]
            s = (t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[1][1] - t[0][1]) * (t[2][0] - t[0][0])
            if abs(s) < 1e-13:
                continue
            if s < 0.0:
                t = [t[0], t[2], t[1]]
            tris.append(t)
        return tris

    ov_area = 0.0
    for t0 in _fan_tris(p0):
        for t1 in _fan_tris(p1):
            clipped = _clip_poly_2d(t0, t1)
            if len(clipped) >= 3:
                ov_area += _poly_area_2d(clipped)
    return min(1.0, ov_area / min_a)


def _fit_plane_newell(pts: list[Vector], ref_normal: Vector) -> tuple[Vector, Vector]:
    """Compute `(centroid, unit_normal)` via Newell's method on an ordered loop of 3D points,
    falling back to largest cross-product triad; oriented to agree with `ref_normal`."""
    n = len(pts)
    ctr = sum(pts, Vector((0.0, 0.0, 0.0))) / max(1, n)
    nx = ny = nz = 0.0
    for i in range(n):
        p0 = pts[i] - ctr
        p1 = pts[(i + 1) % n] - ctr
        nx += (p0.y - p1.y) * (p0.z + p1.z)
        ny += (p0.z - p1.z) * (p0.x + p1.x)
        nz += (p0.x - p1.x) * (p0.y + p1.y)
    nrm = Vector((nx, ny, nz))
    if nrm.length < 1e-10 and n >= 3:
        best_c = Vector((0.0, 0.0, 0.0))
        for i in range(1, n - 1):
            c = (pts[i] - pts[0]).cross(pts[i + 1] - pts[0])
            if c.length > best_c.length:
                best_c = c
        nrm = best_c
    if nrm.length < 1e-10:
        nrm = ref_normal.normalized()
    else:
        nrm.normalize()
    if float(nrm.dot(ref_normal)) < 0.0:
        nrm = -nrm
    return ctr, nrm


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
    vf_detail = _import_vflib_sibling("detail")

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
