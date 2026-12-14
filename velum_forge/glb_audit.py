"""Pure-Python Zero-Dependency Binary GLB 3D Geometry Auditor (`velum_forge.glb_audit`).

Parses any glTF 2.0 binary `.glb` in milliseconds using only `struct`, `json`, and `numpy`
(zero Blender or trimesh required) to verify real 3D mesh craft & structural integrity:
  - Exact per-part & total triangle/vertex counts
  - Degenerate zero-area triangles & needle sliver triangles (aspect ratio > 14:1)
  - Non-manifold edges (shared by >2 faces) & open boundary edges (watertightness)
  - Floating / detached part detection via 3D AABB proximity (8mm seating tolerance)
  - World-space 3D bounding box dimensions vs `asset_spec.json` `dimensions_m`
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any

import numpy as np


_COMP_DTYPE = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
_TYPE_COMPS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _trs_to_mat4(t: list[float] | None, r: list[float] | None, s: list[float] | None) -> np.ndarray:
    tx, ty, tz = (t or [0.0, 0.0, 0.0])[:3]
    sx, sy, sz = (s or [1.0, 1.0, 1.0])[:3]
    qx, qy, qz, qw = (r or [0.0, 0.0, 0.0, 1.0])[:4]
    x2, y2, z2 = qx + qx, qy + qy, qz + qz
    xx, xy, xz = qx * x2, qx * y2, qx * z2
    yy, yz, zz = qy * y2, qy * z2, qz * z2
    wx, wy, wz = qw * x2, qw * y2, qw * z2
    return np.array(
        [
            [(1.0 - (yy + zz)) * sx, (xy - wz) * sy, (xz + wy) * sz, tx],
            [(xy + wz) * sx, (1.0 - (xx + zz)) * sy, (yz - wx) * sz, ty],
            [(xz - wy) * sx, (yz + wx) * sz, (1.0 - (xx + yy)) * sz, tz],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _read_accessor(gltf: dict[str, Any], bin_data: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = _COMP_DTYPE[int(acc["componentType"])]
    comps = _TYPE_COMPS[str(acc["type"])]
    count = int(acc["count"])
    elem_bytes = np.dtype(dtype).itemsize
    base_off = int(bv.get("byteOffset") or 0) + int(acc.get("byteOffset") or 0)
    stride = int(bv.get("byteStride") or (comps * elem_bytes))

    if stride == comps * elem_bytes:
        arr = np.frombuffer(bin_data, dtype=dtype, count=count * comps, offset=base_off)
        return arr.reshape((count, comps)) if comps > 1 else arr.copy()

    out = np.empty((count, comps), dtype=dtype)
    for i in range(count):
        off = base_off + i * stride
        out[i] = np.frombuffer(bin_data, dtype=dtype, count=comps, offset=off)
    return out[:, 0] if comps == 1 else out


def _analyze_part_geometry(verts: np.ndarray, tris: np.ndarray) -> dict[str, Any]:
    if len(tris) == 0 or len(verts) == 0:
        return {
            "tris": 0,
            "verts": int(len(verts)),
            "degenerate_tris": 0,
            "sliver_tris": 0,
            "non_manifold_edges": 0,
            "open_edges": 0,
            "bbox_min": [0.0, 0.0, 0.0],
            "bbox_max": [0.0, 0.0, 0.0],
        }

    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    e01 = v1 - v0
    e12 = v2 - v1
    e20 = v0 - v2

    cross = np.cross(e01, v2 - v0)
    area2 = np.linalg.norm(cross, axis=1)
    area = 0.5 * area2
    degenerate = int(np.sum(area < 1e-10))

    l0 = np.linalg.norm(e01, axis=1)
    l1 = np.linalg.norm(e12, axis=1)
    l2 = np.linalg.norm(e20, axis=1)
    max_e = np.maximum(np.maximum(l0, l1), l2)
    # Aspect ratio = longest edge / altitude = max_e^2 / (2 * area)
    valid = area >= 1e-10
    aspect = np.zeros_like(area)
    aspect[valid] = (max_e[valid] ** 2) / np.maximum(area2[valid], 1e-12)
    slivers = int(np.sum(valid & (aspect > 16.0)))

    # Weld vertices at 0.1mm spatial quantization so split UV/normal seams don't falsely report as open edges
    q = np.round(verts * 10000.0).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    wt = inv[tris]
    edges_a = np.concatenate([wt[:, [0, 1]], wt[:, [1, 2]], wt[:, [2, 0]]], axis=0)
    lo = np.minimum(edges_a[:, 0], edges_a[:, 1])
    hi = np.maximum(edges_a[:, 0], edges_a[:, 1])
    non_self = lo != hi
    lo, hi = lo[non_self], hi[non_self]
    if len(lo):
        keys = (lo.astype(np.int64) << 32) | hi.astype(np.int64)
        _, counts = np.unique(keys, return_counts=True)
        non_manifold = int(np.sum(counts > 2))
        open_edges = int(np.sum(counts == 1))
    else:
        non_manifold = 0
        open_edges = 0

    bmin = verts.min(axis=0).tolist()
    bmax = verts.max(axis=0).tolist()
    return {
        "tris": int(len(tris)),
        "verts": int(len(verts)),
        "degenerate_tris": degenerate,
        "sliver_tris": slivers,
        "non_manifold_edges": non_manifold,
        "open_edges": open_edges,
        "bbox_min": [round(float(x), 4) for x in bmin],
        "bbox_max": [round(float(x), 4) for x in bmax],
    }


def _aabb_gap(a_min: list[float], a_max: list[float], b_min: list[float], b_max: list[float]) -> float:
    dx = max(0.0, max(a_min[0] - b_max[0], b_min[0] - a_max[0]))
    dy = max(0.0, max(a_min[1] - b_max[1], b_min[1] - a_max[1]))
    dz = max(0.0, max(a_min[2] - b_max[2], b_min[2] - a_max[2]))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def audit_glb_geometry(
    glb_path: str | Path,
    *,
    expected_dims_m: dict[str, Any] | None = None,
    floating_gap_m: float = 0.008,
) -> dict[str, Any]:
    """Run fast pure-Python 3D geometry verification directly on a binary `.glb` file."""
    p = Path(glb_path)
    if not p.is_file():
        return {"available": False, "error": f"GLB not found: {p}"}
    try:
        raw = p.read_bytes()
        if len(raw) < 20 or struct.unpack_from("<I", raw, 0)[0] != 0x46546C67:
            return {"available": False, "error": "Invalid GLB magic header"}
        offset = 12
        gltf: dict[str, Any] | None = None
        bin_data: bytes | None = None
        while offset + 8 <= len(raw):
            chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
            start = offset + 8
            if chunk_type == 0x4E4F534A:
                gltf = json.loads(raw[start : start + chunk_len].decode("utf-8"))
            elif chunk_type == 0x004E4942:
                bin_data = raw[start : start + chunk_len]
            offset = start + chunk_len
        if not gltf or bin_data is None:
            return {"available": False, "error": "GLB missing JSON or BIN chunk"}

        parts_out: list[dict[str, Any]] = []
        all_mins: list[list[float]] = []
        all_maxs: list[list[float]] = []

        def _walk(node_idx: int, parent: np.ndarray) -> None:
            nodes = gltf.get("nodes") or []
            if node_idx < 0 or node_idx >= len(nodes):
                return
            node = nodes[node_idx]
            if node.get("matrix"):
                local = np.array(node["matrix"], dtype=np.float64).reshape((4, 4)).T
            else:
                local = _trs_to_mat4(node.get("translation"), node.get("rotation"), node.get("scale"))
            world = parent @ local

            mesh_idx = node.get("mesh")
            if mesh_idx is not None and 0 <= int(mesh_idx) < len(gltf.get("meshes") or []):
                mesh = gltf["meshes"][int(mesh_idx)]
                part_name = str(node.get("name") or mesh.get("name") or f"Part_{mesh_idx}")
                p_verts: list[np.ndarray] = []
                p_tris: list[np.ndarray] = []
                v_off = 0
                for prim in mesh.get("primitives") or []:
                    if prim.get("mode") is not None and int(prim["mode"]) != 4:
                        continue
                    attrs = prim.get("attributes") or {}
                    if "POSITION" not in attrs:
                        continue
                    pos = _read_accessor(gltf, bin_data, int(attrs["POSITION"])).astype(np.float64)
                    if pos.ndim != 2 or pos.shape[1] != 3:
                        continue
                    hom = np.concatenate([pos, np.ones((len(pos), 1), dtype=np.float64)], axis=1)
                    wpos = (hom @ world.T)[:, :3]
                    if prim.get("indices") is not None:
                        idx = _read_accessor(gltf, bin_data, int(prim["indices"])).astype(np.int64).reshape(-1)
                    else:
                        idx = np.arange(len(wpos), dtype=np.int64)
                    tri_n = (len(idx) // 3) * 3
                    if tri_n == 0:
                        continue
                    tris = idx[:tri_n].reshape((-1, 3)) + v_off
                    p_verts.append(wpos)
                    p_tris.append(tris)
                    v_off += len(wpos)
                if p_verts and p_tris:
                    mv = np.vstack(p_verts)
                    mt = np.vstack(p_tris)
                    stats = _analyze_part_geometry(mv, mt)
                    stats["name"] = part_name
                    parts_out.append(stats)
                    all_mins.append(stats["bbox_min"])
                    all_maxs.append(stats["bbox_max"])

            for child in node.get("children") or []:
                _walk(int(child), world)

        scenes = gltf.get("scenes") or []
        scene_idx = int(gltf.get("scene") or 0)
        root_nodes = (
            scenes[scene_idx].get("nodes") or []
            if 0 <= scene_idx < len(scenes)
            else list(range(len(gltf.get("nodes") or [])))
        )
        ident = np.eye(4, dtype=np.float64)
        for rn in root_nodes:
            _walk(int(rn), ident)

        if not parts_out:
            return {"available": False, "error": "No triangle meshes found in GLB"}

        # Detect floating / disconnected parts (>8mm gap from every sibling AABB)
        floating_parts: list[dict[str, Any]] = []
        if len(parts_out) > 1:
            for i, pa in enumerate(parts_out):
                min_gap = min(
                    _aabb_gap(pa["bbox_min"], pa["bbox_max"], pb["bbox_min"], pb["bbox_max"])
                    for j, pb in enumerate(parts_out)
                    if j != i
                )
                pa["min_sibling_gap_m"] = round(min_gap, 4)
                pa["floating"] = bool(min_gap > floating_gap_m)
                if pa["floating"]:
                    floating_parts.append({"part": pa["name"], "gap_mm": round(min_gap * 1000.0, 1)})
        else:
            parts_out[0]["min_sibling_gap_m"] = 0.0
            parts_out[0]["floating"] = False

        gmin = np.min(np.asarray(all_mins, dtype=np.float64), axis=0)
        gmax = np.max(np.asarray(all_maxs, dtype=np.float64), axis=0)
        dims = [round(float(x), 4) for x in (gmax - gmin).tolist()]  # [X width, Y height(glTF), Z depth]

        total_tris = sum(x["tris"] for x in parts_out)
        total_verts = sum(x["verts"] for x in parts_out)
        total_degen = sum(x["degenerate_tris"] for x in parts_out)
        total_slivers = sum(x["sliver_tris"] for x in parts_out)
        total_non_man = sum(x["non_manifold_edges"] for x in parts_out)
        total_open = sum(x["open_edges"] for x in parts_out)

        issues: list[dict[str, Any]] = []
        if total_degen > 0:
            worst = max(parts_out, key=lambda x: x["degenerate_tris"])
            issues.append(
                {
                    "severity": "major",
                    "part": worst["name"],
                    "kind": "glb_degenerate_tris",
                    "detail": f"{total_degen} zero-area degenerate triangle(s) in GLB (worst: {worst['name']})",
                    "fix": "Run `vforge autofix` or weld coincident vertices / dissolve degenerate faces",
                }
            )
        if total_non_man > 0:
            worst = max(parts_out, key=lambda x: x["non_manifold_edges"])
            issues.append(
                {
                    "severity": "major",
                    "part": worst["name"],
                    "kind": "glb_non_manifold",
                    "detail": f"{total_non_man} non-manifold edge(s) shared by >2 faces (worst: {worst['name']})",
                    "fix": "Remove internal T-junction faces or duplicate overlapping shells",
                }
            )
        if total_slivers >= 12:
            worst = max(parts_out, key=lambda x: x["sliver_tris"])
            issues.append(
                {
                    "severity": "minor",
                    "part": worst["name"],
                    "kind": "glb_sliver_tris",
                    "detail": f"{total_slivers} needle sliver triangles (>16:1 aspect ratio, worst: {worst['name']})",
                    "fix": "Clean boolean junction loops or increase bevel miter clearance",
                }
            )
        for fp in floating_parts[:2]:
            issues.append(
                {
                    "severity": "error",
                    "part": fp["part"],
                    "kind": "glb_floating_part",
                    "detail": f"Detached/floating part `{fp['part']}` ({fp['gap_mm']}mm gap from nearest sibling)",
                    "fix": f"Seat `{fp['part']}` flush into its parent socket with >=1mm overlap",
                }
            )

        # Check extreme unit-scale mismatch against asset_spec.json dimensions_m (e.g., 10x/100x cm/mm mistake)
        scale_ratio = None
        if isinstance(expected_dims_m, dict) and expected_dims_m:
            exp_vals = [float(v) for v in expected_dims_m.values() if isinstance(v, (int, float)) and float(v) > 0]
            if exp_vals and max(dims) > 1e-6:
                scale_ratio = round(max(dims) / max(exp_vals), 3)
                if scale_ratio < 0.35 or scale_ratio > 2.8:
                    issues.append(
                        {
                            "severity": "error",
                            "part": parts_out[0]["name"],
                            "kind": "glb_scale_mismatch",
                            "detail": f"3D GLB max dimension is {max(dims):.3f}m vs spec {max(exp_vals):.3f}m ({scale_ratio}x scale error)",
                            "fix": "Apply object scale (Ctrl+A) and verify 1 Blender unit = 1 meter",
                        }
                    )

        return {
            "available": True,
            "glb_path": str(p.resolve()),
            "part_count": len(parts_out),
            "total_tris": total_tris,
            "total_verts": total_verts,
            "degenerate_tris": total_degen,
            "sliver_tris": total_slivers,
            "non_manifold_edges": total_non_man,
            "open_edges": total_open,
            "watertight": bool(total_non_man == 0 and total_open == 0),
            "floating_parts": floating_parts,
            "bbox_m": dims,
            "scale_ratio": scale_ratio,
            "parts": parts_out,
            "issues": issues,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}
