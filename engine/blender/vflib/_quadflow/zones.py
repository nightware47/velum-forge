"""Universal Semantic Zone Tagging & Region Mask Helpers (`vflib._quadflow.zones`).

Canonical v3.0 semantic zone contract shared across ALL 8 Velum Forge genres:
- Face int layer: `vf_zone_id` (`FACE` domain, `INT` type; `0` = untagged legacy default, `1..255` = zone IDs).
- Object custom property: `ob["vf_zone_names"]` = UTF-8 JSON string `'{"1": "visor_top", "2": "band_outer", ...}'`.
- Pure-Python importable outside Blender (lazy/guarded `bpy`/`bmesh`/`mathutils`).
"""
from __future__ import annotations

import json
import re
from typing import Any, Sequence

try:
    import bmesh
    import bpy
    from mathutils import Vector
except ImportError:  # Pure-Python import / test inspection outside Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore[assignment]

from ._core import _import_vflib_sibling

VF_ZONE_LAYER = "vf_zone_id"
VF_ZONE_NAMES_PROP = "vf_zone_names"
VF_ZONE_NAMES_LEGACY_PROP = "vf_zone_table"

_SUBPART_ROLE_ID_TO_NAME: dict[int, str] = {
    0: "primary_host",
    1: "fastened_hardware",
    2: "wrapped_collar",
    3: "tucked_trim",
}


def _normalize_zone_name(zone_name: str | None) -> str:
    """Normalize a semantic zone label to compact snake_case; empty/'untagged' -> ''."""
    raw = str(zone_name or "").strip()
    if not raw or raw.lower() == "untagged":
        return ""
    norm = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("_").lower()
    return "" if norm == "untagged" else norm


def parse_zone_names(obj_or_meta: Any) -> dict[int, str]:
    """Decode `vf_zone_names` (or fallback `vf_zone_table`) from a Blender Object, dict, or JSON str.

    Returns `{int_id: zone_name}` for valid positive integer IDs (`1..255`).
    """
    if obj_or_meta is None:
        return {}
    raw: Any = None
    if isinstance(obj_or_meta, str):
        raw = obj_or_meta
    elif isinstance(obj_or_meta, dict):
        if VF_ZONE_NAMES_PROP in obj_or_meta:
            raw = obj_or_meta.get(VF_ZONE_NAMES_PROP)
        elif VF_ZONE_NAMES_LEGACY_PROP in obj_or_meta:
            raw = obj_or_meta.get(VF_ZONE_NAMES_LEGACY_PROP)
        else:
            # Allow direct `{int_or_str_id: name}` dict pass-through
            raw = obj_or_meta
    elif hasattr(obj_or_meta, "get"):
        raw = obj_or_meta.get(VF_ZONE_NAMES_PROP)
        if raw is None:
            raw = obj_or_meta.get(VF_ZONE_NAMES_LEGACY_PROP)
    if raw is None:
        return {}
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return {}
        try:
            parsed = json.loads(s)
        except Exception:
            return {}
    elif isinstance(raw, dict):
        parsed = raw
    else:
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[int, str] = {}
    for k, v in parsed.items():
        try:
            kid = int(k)
        except (TypeError, ValueError):
            continue
        if kid <= 0:
            continue
        nm = str(v or "").strip()
        if nm:
            out[kid] = nm
    return out


def _encode_zone_names(zone_map: dict[int, str]) -> str:
    ordered = {str(int(k)): str(v) for k, v in sorted(zone_map.items()) if int(k) > 0 and str(v).strip()}
    return json.dumps(ordered, separators=(",", ":"), ensure_ascii=True)


def _store_zone_names(target: Any, zone_map: dict[int, str]) -> None:
    if target is None or not zone_map:
        return
    encoded = _encode_zone_names(zone_map)
    if isinstance(target, dict):
        target[VF_ZONE_NAMES_PROP] = encoded
    else:
        try:
            target[VF_ZONE_NAMES_PROP] = encoded
        except Exception:
            pass


def _get_or_create_zone_layer(bm: Any):
    layers_int = bm.faces.layers.int
    lay = layers_int.get(VF_ZONE_LAYER)
    if lay is None:
        lay = layers_int.new(VF_ZONE_LAYER)
    return lay


def tag_faces_zone(
    bm: Any,
    faces: Sequence[Any],
    zone_name: str | None,
    zone_meta: dict[str, Any] | Any | None = None,
    *,
    overwrite: bool = True,
) -> int:
    """Stamp `vf_zone_id` face int layer on `faces` and allocate/reuse a 1-based ID in `zone_meta`.

    Accepts either a plain Python dict (pre-`finalize_part`) OR a live `bpy.types.Object`.
    Normalized snake_case; empty or `'untagged'` returns `0` without allocating an ID.
    Pre-allocates `vf_zone_id` cleanly so Blender 5.2+ BMesh customdata reallocs stay safe.
    """
    norm = _normalize_zone_name(zone_name)
    if not norm:
        if overwrite and bm is not None and faces:
            lay = bm.faces.layers.int.get(VF_ZONE_LAYER)
            if lay is not None:
                for f in faces:
                    if f is not None and getattr(f, "is_valid", True):
                        f[lay] = 0
        return 0

    zone_map = parse_zone_names(zone_meta)
    rev = {v: k for k, v in zone_map.items()}
    if norm in rev:
        zid = int(rev[norm])
    else:
        next_id = 1
        while next_id in zone_map and next_id < 255:
            next_id += 1
        if next_id > 255:
            next_id = 255
        zid = next_id
        zone_map[zid] = norm
        _store_zone_names(zone_meta, zone_map)

    if bm is not None:
        lay = bm.faces.layers.int.get(VF_ZONE_LAYER)
        if lay is None:
            # Blender 5.2+ BMesh customdata realloc invalidates existing BMFace refs if a new
            # layer is created while faces are held — capture indices first, create layer, re-resolve!
            if hasattr(bm.faces, "index_update"):
                bm.faces.index_update()
            if hasattr(bm.faces, "ensure_lookup_table"):
                bm.faces.ensure_lookup_table()
            face_indices = [
                getattr(f, "index", -1) for f in (faces or ()) if f is not None and getattr(f, "is_valid", True)
            ]
            lay = bm.faces.layers.int.new(VF_ZONE_LAYER)
            if hasattr(bm.faces, "ensure_lookup_table"):
                bm.faces.ensure_lookup_table()
            # Support both live BMesh (indexable bm.faces[idx]) and pure-Python mock BMesh
            if hasattr(bm.faces, "__getitem__") and face_indices and all(isinstance(i, int) and i >= 0 for i in face_indices):
                target_faces = [bm.faces[i] for i in face_indices if 0 <= i < len(bm.faces)]
            else:
                target_faces = [f for f in (faces or ()) if f is not None and getattr(f, "is_valid", True)]
        else:
            target_faces = [f for f in (faces or ()) if f is not None and getattr(f, "is_valid", True)]
        for f in target_faces:
            if f is None or not getattr(f, "is_valid", True):
                continue
            if overwrite or int(f[lay]) == 0:
                f[lay] = zid
    return zid


def apply_zone_metadata(ob: Any, zone_meta: dict[str, Any] | Any | None = None) -> None:
    """Copy `vf_zone_names` JSON string from `zone_meta` onto Blender object `ob`."""
    if ob is None or zone_meta is None:
        return
    incoming = parse_zone_names(zone_meta)
    if not incoming:
        return
    merged = parse_zone_names(ob)
    merged.update(incoming)
    _store_zone_names(ob, merged)


def resolve_face_zone_name(
    ob: Any,
    zone_id: int,
    zone_map: dict[int, str] | None = None,
    *,
    subpart_role_code: int = 0,
    mat_index: int = -1,
) -> str:
    """Resolve a human-readable semantic zone name with zero-breakage legacy fallback chain:
      1. Mapped `vf_zone_names[zone_id]`
      2. `role:<vf_subpart_role>` (`fastened_hardware` / `wrapped_collar` / `tucked_trim`)
      3. `arch:<vf_arch_role>` or `sc_part`
      4. Material slot name (when multi-material) or `<ob.name>:untagged`.
    """
    zid = int(zone_id or 0)
    zmap = zone_map if zone_map is not None else parse_zone_names(ob)
    if zid > 0 and zid in zmap:
        return zmap[zid]

    rc = int(subpart_role_code or 0)
    if rc > 0 and rc in _SUBPART_ROLE_ID_TO_NAME:
        return f"role:{_SUBPART_ROLE_ID_TO_NAME[rc]}"

    ob_name = str(getattr(ob, "name", "") or "Mesh")
    if ob is not None and hasattr(ob, "get"):
        arch_role = str(ob.get("vf_arch_role") or "").strip()
        if arch_role:
            return f"arch:{arch_role}"
        sc_part = str(ob.get("sc_part") or "").strip()
        if sc_part and sc_part != ob_name:
            return sc_part

    slots = getattr(ob, "material_slots", None)
    if slots is not None and len(slots) > 1 and 0 <= int(mat_index) < len(slots):
        mat = getattr(slots[int(mat_index)], "material", None)
        if mat is not None and getattr(mat, "name", None):
            return f"mat:{mat.name}"

    return f"{ob_name}:untagged"


def remap_and_merge_zones(src_objs: Sequence[Any], dst_ob: Any) -> dict[int, str]:
    """Remap colliding `vf_zone_id` layers across `src_objs` prior to join and write merged `vf_zone_names` on `dst_ob`.

    When called *before* `bpy.ops.object.join()` with `dst_ob=src_objs[0]`, each source mesh's
    `vf_zone_id` face int layer is remapped into a unified collision-free ID table (`1..255`),
    and the merged JSON string is stamped onto `dst_ob["vf_zone_names"]`.
    Returns `{new_id: zone_name}` (empty dict if no sources carry zone metadata — O(0) fast path).
    """
    objs = [o for o in (src_objs or ()) if o is not None and getattr(o, "type", None) == "MESH"]
    maps = [parse_zone_names(o) for o in objs]
    if not any(maps):
        return {}

    merged: dict[int, str] = {}
    name_to_new: dict[str, int] = {}
    next_id = 1
    remapped_ptrs: set[int] = set()

    for ob, zmap in zip(objs, maps):
        if not zmap:
            continue
        old_to_new: dict[int, int] = {}
        for old_id, zname in sorted(zmap.items()):
            norm = _normalize_zone_name(zname) or zname
            if norm in name_to_new:
                new_id = name_to_new[norm]
            else:
                new_id = min(255, next_id)
                if next_id < 255:
                    next_id += 1
                name_to_new[norm] = new_id
                merged[new_id] = norm
            old_to_new[int(old_id)] = new_id

        needs_remap = any(k != v for k, v in old_to_new.items())
        if needs_remap and bmesh is not None and getattr(ob, "data", None) is not None:
            me = ob.data
            if VF_ZONE_LAYER in getattr(me, "attributes", ()):
                me_ptr = me.as_pointer() if hasattr(me, "as_pointer") else id(me)
                # Guard linked instances / shared Mesh datablocks: make single-user copy before in-place remap
                # so external siblings are never corrupted and a second joined instance is never double-remapped!
                if getattr(me, "users", 1) > 1 and hasattr(me, "copy"):
                    me = me.copy()
                    ob.data = me
                    me_ptr = me.as_pointer() if hasattr(me, "as_pointer") else id(me)
                elif me_ptr in remapped_ptrs:
                    continue
                remapped_ptrs.add(me_ptr)
                bm = bmesh.new()
                bm.from_mesh(me)
                lay = bm.faces.layers.int.get(VF_ZONE_LAYER)
                if lay is not None:
                    for f in bm.faces:
                        cur = int(f[lay])
                        if cur in old_to_new:
                            f[lay] = old_to_new[cur]
                bm.to_mesh(me)
                bm.free()
                me.update()

    if dst_ob is not None and merged:
        _store_zone_names(dst_ob, merged)
    return merged


def _resolve_scene_scale(scene: Any = None) -> float:
    core_mod = _import_vflib_sibling("core")
    if core_mod is not None and hasattr(core_mod, "get_scene_scale"):
        try:
            val = float(core_mod.get_scene_scale(scene) or 1.0)
            if val > 1e-6:
                return val
        except Exception:
            pass
    sc = scene
    if sc is None and bpy is not None:
        sc = getattr(bpy.context, "scene", None)
    if sc is not None and hasattr(sc, "get"):
        try:
            val = float(sc.get("vf_scene_scale", 1.0) or 1.0)
            if val > 1e-6:
                return val
        except (TypeError, ValueError):
            pass
    return 1.0


def get_zone_centroids_world(
    ob: Any,
    bm_world: Any = None,
    *,
    scene_scale: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute per-zone world-space metrics normalized to physical `1:1 m` meters / millimeters.

    Returns `{zone_name: {zone_id, face_count, tri_count, centroid_m, centroid_mm, bbox_mm}}`.
    Automatically divides Blender-unit coordinates by `vf_scene_scale` (so `4.0x` building `.blend`s
    report exact physical `1:1 m` millimeters).
    """
    if ob is None or (bm_world is None and (bmesh is None or getattr(ob, "data", None) is None)):
        return {}

    scale = float(scene_scale) if (scene_scale is not None and float(scene_scale) > 1e-6) else _resolve_scene_scale()
    inv_scale = 1.0 / scale
    mm_factor = 1000.0 * inv_scale

    created_bm = False
    bm = bm_world
    if bm is None:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        mw = getattr(ob, "matrix_world", None)
        if mw is not None:
            bm.transform(mw)
        created_bm = True

    try:
        zmap = parse_zone_names(ob)
        zlay = bm.faces.layers.int.get(VF_ZONE_LAYER)
        rlay = bm.faces.layers.int.get("vf_subpart_role")

        accum: dict[str, dict[str, Any]] = {}
        for f in bm.faces:
            zid = int(f[zlay]) if zlay is not None else 0
            rcode = int(f[rlay]) if rlay is not None else 0
            zname = resolve_face_zone_name(
                ob,
                zid,
                zmap,
                subpart_role_code=rcode,
                mat_index=int(getattr(f, "material_index", -1)),
            )
            entry = accum.get(zname)
            if entry is None:
                entry = {
                    "zone_id": zid,
                    "face_count": 0,
                    "tri_count": 0,
                    "sum_x": 0.0,
                    "sum_y": 0.0,
                    "sum_z": 0.0,
                    "weight": 0.0,
                    "lo": [float("inf"), float("inf"), float("inf")],
                    "hi": [float("-inf"), float("-inf"), float("-inf")],
                }
                accum[zname] = entry

            area = max(float(f.calc_area()), 1e-12)
            cen = f.calc_center_median()
            entry["face_count"] += 1
            entry["tri_count"] += max(1, len(f.verts) - 2)
            entry["sum_x"] += float(cen.x) * area
            entry["sum_y"] += float(cen.y) * area
            entry["sum_z"] += float(cen.z) * area
            entry["weight"] += area
            for v in f.verts:
                co = v.co
                if co.x < entry["lo"][0]:
                    entry["lo"][0] = float(co.x)
                if co.y < entry["lo"][1]:
                    entry["lo"][1] = float(co.y)
                if co.z < entry["lo"][2]:
                    entry["lo"][2] = float(co.z)
                if co.x > entry["hi"][0]:
                    entry["hi"][0] = float(co.x)
                if co.y > entry["hi"][1]:
                    entry["hi"][1] = float(co.y)
                if co.z > entry["hi"][2]:
                    entry["hi"][2] = float(co.z)

        out: dict[str, dict[str, Any]] = {}
        for zname, e in accum.items():
            w = max(e["weight"], 1e-12)
            cx = (e["sum_x"] / w) * inv_scale
            cy = (e["sum_y"] / w) * inv_scale
            cz = (e["sum_z"] / w) * inv_scale
            lo = e["lo"]
            hi = e["hi"]
            out[zname] = {
                "zone_id": int(e["zone_id"]),
                "face_count": int(e["face_count"]),
                "tri_count": int(e["tri_count"]),
                "centroid_m": [round(cx, 5), round(cy, 5), round(cz, 5)],
                "centroid_mm": [round(cx * 1000.0, 2), round(cy * 1000.0, 2), round(cz * 1000.0, 2)],
                "bbox_mm": [
                    round(lo[0] * mm_factor, 2),
                    round(lo[1] * mm_factor, 2),
                    round(lo[2] * mm_factor, 2),
                    round(hi[0] * mm_factor, 2),
                    round(hi[1] * mm_factor, 2),
                    round(hi[2] * mm_factor, 2),
                ],
            }
        return out
    finally:
        if created_bm:
            bm.free()


def extract_region_masks_from_zone_map(
    zone_id_rgba: Any,
    zone_lookup: dict[Any, Any],
    *,
    merge_by_zone_name: bool = False,
) -> dict[str, Any]:
    """Pure-NumPy decoder for the canonical shared `ref_audit.render_model_zone_id_map` RGBA pass.

    Channel packing contract (100% bit-exact on Blender 5.3.1 EEVEE & Cycles):
      - `R = vf_zone_id % 256` (`0` = untagged, `1..255` zones per object)
      - `G = obj_pass_idx % 256` (low byte of 1-based `ob.pass_index`)
      - `B = (obj_pass_idx // 256) % 256` (high byte -> up to 32,767 objects x 255 zones)
      - Valid pixels strictly require `A == 255` (rejects anti-aliased edge bleed!).

    `zone_lookup` maps either `(obj_pass_idx, zone_id) -> zone_name | (obj_name, zone_name)` OR
    packed int `(obj_pass_idx << 8) | zone_id -> zone_name | (obj_name, zone_name)`.
    """
    if np is None:
        raise RuntimeError("numpy is required for extract_region_masks_from_zone_map")

    arr = np.asarray(zone_id_rgba)
    if arr.ndim != 3 or arr.shape[2] < 4:
        raise ValueError(f"Expected (H, W, 4) RGBA zone map, got shape {arr.shape}")
    if arr.dtype != np.uint8:
        if np.issubdtype(arr.dtype, np.floating) and float(np.max(arr)) <= 1.0001:
            arr_u8 = np.clip(np.rint(arr * 255.0), 0, 255).astype(np.uint8)
        else:
            arr_u8 = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
    else:
        arr_u8 = arr

    valid = arr_u8[:, :, 3] == 255
    r_zid = arr_u8[:, :, 0].astype(np.int32)
    g_lo = arr_u8[:, :, 1].astype(np.int32)
    b_hi = arr_u8[:, :, 2].astype(np.int32)
    oid = g_lo + (b_hi << 8)
    packed = (oid << 8) | r_zid

    norm_lookup: dict[int, tuple[str, str]] = {}
    for k, v in (zone_lookup or {}).items():
        if isinstance(k, tuple) and len(k) == 2:
            pk = (int(k[0]) << 8) | (int(k[1]) & 0xFF)
        else:
            pk = int(k)
        if isinstance(v, tuple) and len(v) == 2:
            norm_lookup[pk] = (str(v[0]), str(v[1]))
        else:
            norm_lookup[pk] = ("", str(v))

    present_keys = np.unique(packed[valid]) if bool(np.any(valid)) else np.empty((0,), dtype=np.int32)
    masks: dict[str, Any] = {}
    for pk_val in present_keys:
        pk = int(pk_val)
        if pk == 0:
            continue
        obj_i = pk >> 8
        zid_i = pk & 0xFF
        mask = valid & (packed == pk)
        if not bool(np.any(mask)):
            continue
        hit = norm_lookup.get(pk) or norm_lookup.get(obj_i << 8)
        if hit is not None:
            obj_name, zname = hit
            if merge_by_zone_name or not obj_name or zname.startswith(f"{obj_name}:"):
                key_label = zname
            elif zid_i == 0:
                key_label = zname or obj_name
            else:
                key_label = f"{obj_name}:{zname}" if not merge_by_zone_name else zname
        else:
            key_label = f"obj_{obj_i}:zone_{zid_i}" if zid_i > 0 else f"obj_{obj_i}"

        if key_label in masks:
            masks[key_label] = masks[key_label] | mask
        else:
            masks[key_label] = mask

    return masks
