"""Pure-Python Zero-Dependency Binary GLB 3D Geometry Auditor (`velum_forge.glb_audit`).

Parses any glTF 2.0 binary `.glb` in milliseconds using only `struct`, `json`, and `numpy`
(zero Blender or trimesh required) to verify real 3D mesh craft & structural integrity:
  - Zero-byte / corrupt GLB header & chunk guard
  - Exact per-part & total triangle/vertex counts
  - Degenerate zero-area triangles & needle sliver triangles (aspect ratio > 16:1)
  - Non-manifold edges (shared by >2 faces) & open boundary edges (watertightness)
  - Floating / detached part detection via 3D AABB proximity (with 4x ARCH_SCALE awareness)
  - World-space 3D bounding box dimensions vs `asset_spec.json` (`dimensions_m` / `length_m`),
    explicitly recognizing Velum Forge `4.0x` `ARCH_SCALE` building exports without false failures.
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
_ARCH_KINDS = {"building", "arch", "architecture", "landmark", "interior"}
_SKIP_FLOAT_PREFIXES = ("socket_", "off_", "alt_", "helper_", "cage_")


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


def _analyze_part_geometry(
    verts: np.ndarray,
    tris: np.ndarray,
    *,
    weld_quant_inv: float = 10000.0,
) -> dict[str, Any]:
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
    valid = area >= 1e-10
    aspect = np.zeros_like(area)
    aspect[valid] = (max_e[valid] ** 2) / np.maximum(area2[valid], 1e-12)
    slivers = int(np.sum(valid & (aspect > 16.0)))

    # Weld vertices at spatial quantization so split UV/normal seams don't falsely report as open edges
    q = np.round(verts * weld_quant_inv).astype(np.int64)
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


def _extract_expected_max_dim_m(
    expected_dims_m: dict[str, Any] | list[float] | tuple[float, ...] | None,
    asset_spec: dict[str, Any] | None,
) -> float | None:
    vals: list[float] = []
    if isinstance(expected_dims_m, dict):
        vals.extend(float(v) for v in expected_dims_m.values() if isinstance(v, (int, float)) and float(v) > 0)
    elif isinstance(expected_dims_m, (list, tuple)):
        vals.extend(float(v) for v in expected_dims_m if isinstance(v, (int, float)) and float(v) > 0)

    if not vals and isinstance(asset_spec, dict):
        spec_dims = asset_spec.get("dimensions_m")
        if isinstance(spec_dims, dict):
            vals.extend(float(v) for v in spec_dims.values() if isinstance(v, (int, float)) and float(v) > 0)
        elif isinstance(spec_dims, (list, tuple)):
            vals.extend(float(v) for v in spec_dims if isinstance(v, (int, float)) and float(v) > 0)
        if not vals:
            for k in ("length_m", "width_m", "height_m", "depth_m", "frontage_m"):
                v = asset_spec.get(k)
                if isinstance(v, (int, float)) and float(v) > 0:
                    vals.append(float(v))
    return max(vals) if vals else None


def _is_arch_kind(kind: str | None, asset_spec: dict[str, Any] | None) -> bool:
    candidates: list[str] = []
    if kind:
        candidates.append(str(kind).strip().lower())
    if isinstance(asset_spec, dict):
        for k in ("kind", "canonical_kind", "category"):
            val = asset_spec.get(k)
            if val:
                candidates.append(str(val).strip().lower())
    return any(c in _ARCH_KINDS for c in candidates)


def discover_primary_glb(asset_dir: str | Path) -> Path | None:
    """Locate the primary exported `.glb` in `asset_dir` (preferring LOD0 and export folders)."""
    ad = Path(asset_dir).resolve()
    if ad.is_file() and ad.suffix.lower() == ".glb":
        return ad
    if not ad.is_dir():
        return None
    candidates: list[tuple[int, int, str, Path]] = []
    search_dirs = [
        (0, ad / "export"),
        (0, ad / "exports"),
        (1, ad / "roblox"),
        (2, ad),
        (3, ad / "lods"),
    ]
    seen: set[Path] = set()
    for dir_rank, sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for fp in sorted(sdir.glob("*.glb")):
            rp = fp.resolve()
            if rp in seen or not rp.is_file():
                continue
            seen.add(rp)
            low = fp.stem.lower()
            if "lod0" in low:
                name_rank = 0
            elif any(tok in low for tok in ("lod1", "lod2", "lod3")):
                name_rank = 3
            else:
                name_rank = 1
            candidates.append((name_rank, dir_rank, fp.name.lower(), rp))
    if not candidates:
        return None
    candidates.sort(key=lambda t: (t[0], t[1], t[2]))
    return candidates[0][3]


def audit_glb_geometry(
    glb_path: str | Path,
    *,
    expected_dims_m: dict[str, Any] | list[float] | tuple[float, ...] | None = None,
    asset_spec: dict[str, Any] | None = None,
    kind: str | None = None,
    allow_arch_scale_4x: bool = True,
    floating_gap_m: float = 0.008,
) -> dict[str, Any]:
    """Run fast pure-Python 3D geometry verification directly on a binary `.glb` file."""
    p = Path(glb_path)
    if not p.is_file():
        return {"available": False, "passed": False, "error": f"GLB not found: {p}"}
    try:
        file_size = p.stat().st_size
        if file_size == 0:
            return {
                "available": False,
                "passed": False,
                "zero_byte_corrupt": True,
                "glb_path": str(p.resolve()),
                "error": f"Zero-byte corrupt GLB file: {p.name}",
                "issues": [
                    {
                        "severity": "error",
                        "part": p.name,
                        "kind": "glb_zero_byte",
                        "detail": f"Exported GLB `{p.name}` is 0 bytes (corrupt/truncated export)",
                        "fix": "Re-export the GLB cleanly via `vforge run` and verify atomic write",
                    }
                ],
            }
        raw = p.read_bytes()
        if len(raw) < 20 or struct.unpack_from("<I", raw, 0)[0] != 0x46546C67:
            return {"available": False, "passed": False, "error": "Invalid GLB magic header"}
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
            return {"available": False, "passed": False, "error": "GLB missing JSON or BIN chunk"}

        # First pass: collect transformed mesh geometry and global bbox so 4x ARCH_SCALE can be detected
        # before running spatial quantization / floating tolerances.
        raw_parts: list[tuple[str, str, np.ndarray, np.ndarray]] = []
        materials = gltf.get("materials") or []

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
                mat_name = ""
                v_off = 0
                for prim in mesh.get("primitives") or []:
                    if prim.get("mode") is not None and int(prim["mode"]) != 4:
                        continue
                    attrs = prim.get("attributes") or {}
                    if "POSITION" not in attrs:
                        continue
                    if not mat_name and prim.get("material") is not None:
                        mi = int(prim["material"])
                        if 0 <= mi < len(materials):
                            mat_name = str(materials[mi].get("name") or "")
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
                    raw_parts.append((part_name, mat_name, np.vstack(p_verts), np.vstack(p_tris)))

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

        if not raw_parts:
            return {"available": False, "passed": False, "error": "No triangle meshes found in GLB"}

        pre_mins = np.min(np.vstack([mv.min(axis=0) for _, _, mv, _ in raw_parts]), axis=0)
        pre_maxs = np.max(np.vstack([mv.max(axis=0) for _, _, mv, _ in raw_parts]), axis=0)
        dims = [round(float(x), 4) for x in (pre_maxs - pre_mins).tolist()]

        expected_max = _extract_expected_max_dim_m(expected_dims_m, asset_spec)
        arch_asset = _is_arch_kind(kind, asset_spec)
        scale_ratio: float | None = None
        detected_arch_scale_4x = False
        if expected_max is not None and max(dims) > 1e-6:
            scale_ratio = round(max(dims) / expected_max, 3)
            if allow_arch_scale_4x and (arch_asset or (kind is None and asset_spec is None)) and (3.5 <= scale_ratio <= 4.5):
                detected_arch_scale_4x = True
        elif allow_arch_scale_4x and isinstance(asset_spec, dict) and float(asset_spec.get("arch_scale") or 0.0) == 4.0:
            detected_arch_scale_4x = True

        # Calibrate weld quantization and floating tolerance when 4x ARCH_SCALE is active
        scale_mult = 4.0 if detected_arch_scale_4x else 1.0
        weld_quant_inv = 10000.0 / scale_mult
        effective_floating_gap_m = float(floating_gap_m) * scale_mult

        parts_out: list[dict[str, Any]] = []
        for part_name, mat_name, mv, mt in raw_parts:
            stats = _analyze_part_geometry(mv, mt, weld_quant_inv=weld_quant_inv)
            stats["name"] = part_name
            if mat_name:
                stats["material"] = mat_name
            parts_out.append(stats)

        # Detect floating / disconnected parts (> effective_floating_gap_m from every sibling AABB)
        floating_parts: list[dict[str, Any]] = []
        if len(parts_out) > 1:
            for i, pa in enumerate(parts_out):
                low_name = pa["name"].lower()
                skip_float = low_name.startswith(_SKIP_FLOAT_PREFIXES) or "_alt_" in low_name
                min_gap = min(
                    _aabb_gap(pa["bbox_min"], pa["bbox_max"], pb["bbox_min"], pb["bbox_max"])
                    for j, pb in enumerate(parts_out)
                    if j != i
                )
                pa["min_sibling_gap_m"] = round(min_gap, 4)
                pa["floating"] = bool((not skip_float) and (min_gap > effective_floating_gap_m))
                if pa["floating"]:
                    floating_parts.append({"part": pa["name"], "gap_mm": round((min_gap / scale_mult) * 1000.0, 1)})
        else:
            parts_out[0]["min_sibling_gap_m"] = 0.0
            parts_out[0]["floating"] = False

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
                    "fix": "Weld coincident vertices or dissolve zero-area faces in the build script and re-export",
                }
            )
        if total_non_man > 0:
            worst = max(parts_out, key=lambda x: x["non_manifold_edges"])
            issues.append(
                {
                    "severity": "error",
                    "part": worst["name"],
                    "kind": "glb_non_manifold",
                    "detail": f"{total_non_man} non-manifold edge(s) shared by >2 faces (worst: {worst['name']})",
                    "fix": "Remove internal T-junction faces or duplicate overlapping shells and re-export",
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
                    "fix": "Clean boolean junction loops or preserve bay-boundary loops before export",
                }
            )
        for fp in floating_parts[:4]:
            issues.append(
                {
                    "severity": "minor" if arch_asset else "major",
                    "part": fp["part"],
                    "kind": "glb_floating_part",
                    "detail": f"Detached/floating part `{fp['part']}` ({fp['gap_mm']}mm gap from nearest sibling)",
                    "fix": f"Seat `{fp['part']}` flush into its parent surface or socket at 0.0000mm",
                }
            )

        if scale_ratio is not None and not detected_arch_scale_4x:
            if scale_ratio < 0.35 or scale_ratio > 2.8:
                issues.append(
                    {
                        "severity": "error",
                        "part": parts_out[0]["name"],
                        "kind": "glb_scale_mismatch",
                        "detail": (
                            f"3D GLB max dimension is {max(dims):.3f}m vs spec {expected_max:.3f}m "
                            f"({scale_ratio}x scale error)"
                        ),
                        "fix": "Apply object scale (Ctrl+A) and verify 1:1m GLB export (or 4x ARCH_SCALE for buildings)",
                    }
                )

        has_error = any(iss["severity"] == "error" for iss in issues)
        return {
            "available": True,
            "passed": not has_error,
            "glb_path": str(p.resolve()),
            "file_size_bytes": file_size,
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
            "bbox_normalized_m": [round(x / scale_mult, 4) for x in dims],
            "scale_ratio": scale_ratio,
            "detected_arch_scale_4x": detected_arch_scale_4x,
            "parts": parts_out,
            "issues": issues,
        }
    except Exception as exc:
        return {"available": False, "passed": False, "error": str(exc)}


def audit_asset_glb(asset_dir: str | Path, *, glb_path: str | Path | None = None) -> dict[str, Any]:
    """Discover the primary GLB and `asset_spec.json` in `asset_dir` and run `audit_glb_geometry`."""
    ad = Path(asset_dir).resolve()
    target_dir = ad.parent if ad.is_file() else ad
    spec_data: dict[str, Any] = {}
    spec_file = target_dir / "asset_spec.json"
    if spec_file.is_file():
        try:
            loaded = json.loads(spec_file.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                spec_data = loaded
        except Exception:
            spec_data = {}

    resolved_glb = Path(glb_path).resolve() if glb_path else discover_primary_glb(ad)
    if resolved_glb is None:
        return {"available": False, "passed": True, "error": "No exported .glb found in asset directory", "issues": []}

    return audit_glb_geometry(
        resolved_glb,
        asset_spec=spec_data or None,
        kind=str(spec_data.get("kind") or "") or None,
        allow_arch_scale_4x=True,
    )
