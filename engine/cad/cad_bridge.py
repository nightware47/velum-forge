"""Precision B-Rep CAD (build123d) <-> Mesh/QA/Decimation bridge for Velum Forge.

Provides importable helpers (`export_cad_part`, `export_cad_assembly`, `inspect_mesh_file`)
and CLI subcommands (`inspect`, `step-to-glb`, `decimate`, `repair`).

Conventions:
- Modeling coordinates inside build123d scripts and Blender: 1 unit = 1.0 meter, +Z = Up.
- GLB export converts Z-up -> glTF Y-up once, welding vertices via trimesh (`process=True`)
  so Blender's glTF importer produces clean watertight meshes at exact 1:1 meter scale.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

import numpy as np

try:
    import pymeshlab
except ImportError:
    pymeshlab = None  # type: ignore[assignment]

try:
    import trimesh
except ImportError:
    trimesh = None  # type: ignore[assignment]

try:
    from build123d import Compound, Shape, Unit, export_step, import_step
except ImportError:
    Compound = Shape = Unit = export_step = import_step = None  # type: ignore[assignment]

STUDS_PER_METER_SCLIB = 3.0
ROBLOX_METERS_PER_STUD = 0.28
ROBLOX_MAX_TRIS_PER_PART = 20000
MIN_STACKED_PART_CLEARANCE_M = 0.002  # >= 2 mm axial/surface clearance between stacked multi-material CAD sub-parts


def _load_vflib_detail_module():
    """Load pure-Python `engine/blender/vflib/detail.py` directly without importing `bpy`."""
    detail_path = Path(__file__).resolve().parents[1] / "blender" / "vflib" / "detail.py"
    spec = importlib.util.spec_from_file_location("_velum_vflib_detail", str(detail_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not locate vflib/detail.py at {detail_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_DETAIL_MOD = _load_vflib_detail_module()
DETAIL_TIERS = _DETAIL_MOD.DETAIL_TIERS
resolve_detail_tier = _DETAIL_MOD.resolve_detail_tier


def _resolve_cad_params(
    detail_tier: str | dict[str, Any] | None = "standard",
    linear_deflection: float | None = None,
    angular_deflection: float | None = None,
    max_tris: int | None = None,
) -> tuple[str, float, float, int]:
    """Resolve effective `(tier_name, linear_deflection, angular_deflection, max_tris_cap)`."""
    tier = resolve_detail_tier(detail_tier)
    lin = float(linear_deflection) if linear_deflection is not None else float(tier.cad_linear_deflection)
    ang = float(angular_deflection) if angular_deflection is not None else float(tier.cad_angular_deflection)
    if max_tris is not None:
        cap = int(max_tris)
    elif not tier.enabled:
        cap = 0
    else:
        cap = int(tier.cad_max_tris_per_prop)
    return str(tier.name), lin, ang, max(0, cap)

# Blender/CAD (+X right, +Y forward, +Z up) -> glTF (+X right, +Y up, -Z forward)
R_ZUP_TO_GLTF = np.array(
    [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ],
    dtype=float,
)
R_GLTF_TO_ZUP = R_ZUP_TO_GLTF.T


def _parse_rgba(color: Any) -> list[int]:
    if color is None:
        return [195, 200, 208, 255]
    if isinstance(color, str):
        s = color.lstrip("#")
        if len(s) == 6:
            return [int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255]
        if len(s) == 8:
            return [int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16)]
    if hasattr(color, "to_tuple"):
        vals = color.to_tuple()
        return [int(round(max(0.0, min(1.0, v)) * 255)) for v in (list(vals) + [1.0])[:4]]
    if isinstance(color, (tuple, list)):
        vals = list(color)
        if all(isinstance(v, float) and v <= 1.0 for v in vals):
            vals = [int(round(max(0.0, min(1.0, v)) * 255)) for v in vals]
        else:
            vals = [int(v) for v in vals]
        return (vals + [255])[:4]
    return [195, 200, 208, 255]


def _decimate_trimesh_qem(mesh: trimesh.Trimesh, target_tris: int) -> trimesh.Trimesh:
    """In-memory PyMeshLab Quadric Edge Collapse keeping sharp planes and watertight winding."""
    if target_tris <= 0 or len(mesh.faces) <= target_tris:
        return mesh
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int32)))
    ms.meshing_decimation_quadric_edge_collapse(
        targetfacenum=int(target_tris),
        preservenormal=True,
        preserveboundary=True,
        preservetopology=True,
        planarquadric=True,
    )
    cm = ms.current_mesh()
    dec = trimesh.Trimesh(vertices=cm.vertex_matrix(), faces=cm.face_matrix(), process=True)
    dec.update_faces(dec.nondegenerate_faces(height=1e-8))
    dec.remove_unreferenced_vertices()
    if not dec.is_winding_consistent:
        dec.fix_normals()
    if dec.is_watertight and dec.volume < 0:
        dec.invert()
    return dec


def _shape_to_trimesh(
    shape: Shape,
    *,
    linear_deflection: float = 0.0032,
    angular_deflection: float = 0.45,
    max_tris: int = 0,
    scale_factor: float = 1.0,
    color: Any = None,
    metallic: float = 0.2,
    roughness: float = 0.45,
) -> trimesh.Trimesh:
    # OpenCascade's BRepMesh_IncrementalMesh is calibrated for millimeter coordinates (~1e-4 precision floor).
    # Meter-scale CAD shapes with sub-millimeter fillets (`linear_deflection < 0.01`) can develop micro-cracks
    # and bloated triangles if meshed directly in meters; scaling 1000x into mm-space for tessellation and
    # multiplying vertices by 0.001 keeps exact 1:1 m dimensions while producing crisp, 100% watertight meshes.
    tess_shape = shape
    tess_tol = float(linear_deflection)
    inv_scale = 1.0
    if tess_tol < 0.01 and hasattr(shape, "scale") and hasattr(shape, "bounding_box"):
        try:
            bb = shape.bounding_box()
            max_dim = max(float(bb.size.X), float(bb.size.Y), float(bb.size.Z))
            if 0.0 < max_dim < 25.0:
                tess_shape = shape.scale(1000.0)
                tess_tol = tess_tol * 1000.0
                inv_scale = 0.001
        except Exception:
            tess_shape = shape
            tess_tol = float(linear_deflection)
            inv_scale = 1.0

    try:
        from OCP.BRepTools import BRepTools

        if getattr(tess_shape, "wrapped", None) is not None:
            BRepTools.Clean_s(tess_shape.wrapped)
    except Exception:
        pass

    verts, tris = tess_shape.tessellate(tolerance=tess_tol, angular_tolerance=angular_deflection)
    if not verts or not tris:
        raise ValueError("Shape tessellation produced empty geometry.")

    v_arr = np.array([tuple(v) for v in verts], dtype=float) * (float(scale_factor) * inv_scale)
    f_arr = np.array(tris, dtype=int)
    mesh = trimesh.Trimesh(vertices=v_arr, faces=f_arr, process=True)
    nondeg = mesh.nondegenerate_faces(height=1e-8)
    if not np.all(nondeg):
        cand = mesh.copy()
        cand.update_faces(nondeg)
        cand.remove_unreferenced_vertices()
        # Only drop sliver triangles if doing so does not punch a pinhole in an already watertight solid!
        if cand.is_watertight or not mesh.is_watertight:
            mesh = cand
    mesh.remove_unreferenced_vertices()
    if not mesh.is_winding_consistent:
        mesh.fix_normals()
    if mesh.is_watertight and mesh.volume < 0:
        mesh.invert()
    if max_tris > 0 and len(mesh.faces) > max_tris:
        mesh = _decimate_trimesh_qem(mesh, max_tris)
    mesh.apply_transform(R_ZUP_TO_GLTF)

    rgba = _parse_rgba(color if color is not None else getattr(shape, "color", None))
    mat = trimesh.visual.material.PBRMaterial(
        baseColorFactor=rgba,
        metallicFactor=float(metallic),
        roughnessFactor=float(roughness),
    )
    mesh.visual = trimesh.visual.TextureVisuals(material=mat)
    return mesh


def check_mesh_hygiene(mesh: Any, *, part_name: str = "Part") -> dict[str, Any]:
    """Check a single CAD mesh for degenerate zero-area triangles and intra-mesh coplanar-overlapping faces."""
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(faces) == 0:
        return {"degenerate_tris": 0, "coplanar_overlap_pairs": 0, "warnings": [f"{part_name}: empty mesh"]}

    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    degen_count = int(np.sum(areas < 1e-10))

    # Quantize non-degenerate face centroids into 0.2 mm cells to catch duplicate/coplanar-overlapping faces
    valid_mask = areas >= 1e-10
    coplanar_pairs = 0
    if np.any(valid_mask):
        valid_idx = np.nonzero(valid_mask)[0]
        centroids = (v0[valid_idx] + v1[valid_idx] + v2[valid_idx]) / 3.0
        norms = cross[valid_idx] / np.maximum(2.0 * areas[valid_idx][:, None], 1e-15)
        cell_size = 2e-4
        buckets: dict[tuple[int, int, int], list[int]] = {}
        for local_i, c in enumerate(centroids):
            key = (int(round(c[0] / cell_size)), int(round(c[1] / cell_size)), int(round(c[2] / cell_size)))
            prev = buckets.get(key)
            if prev is not None:
                ni = norms[local_i]
                ci = centroids[local_i]
                for pj in prev:
                    if float(np.linalg.norm(ci - centroids[pj])) < 1.5e-4:
                        if abs(float(np.dot(ni, norms[pj]))) > 0.999:
                            coplanar_pairs += 1
                            break
                prev.append(local_i)
            else:
                buckets[key] = [local_i]

    warnings: list[str] = []
    if degen_count > 0:
        warnings.append(f"{part_name}: {degen_count} degenerate zero-area triangle(s) (< 1e-10 m^2)")
    if coplanar_pairs > 0:
        warnings.append(
            f"{part_name}: {coplanar_pairs} coplanar-overlapping triangle pair(s) (z-fighting risk)"
        )
    return {
        "degenerate_tris": degen_count,
        "coplanar_overlap_pairs": coplanar_pairs,
        "warnings": warnings,
    }


def check_assembly_clearances(
    named_meshes: dict[str, Any] | Sequence[tuple[str, Any]],
    *,
    min_clearance: float = MIN_STACKED_PART_CLEARANCE_M,
) -> dict[str, Any]:
    """Audit stacked multi-material CAD sub-parts (e.g. hub vs rotor vs caliper) for `< 2 mm` coplanar/axial overlap."""
    pairs = list(named_meshes.items()) if isinstance(named_meshes, dict) else list(named_meshes)
    mc = max(1e-4, float(min_clearance))
    violations: list[dict[str, Any]] = []
    warnings: list[str] = []

    if len(pairs) < 2:
        return {"min_clearance_m": mc, "violations": violations, "warnings": warnings}

    # Precompute major planar face slabs per sub-part (faces aligned with X/Y/Z or general normals)
    part_info = []
    for pname, m in pairs:
        bmin, bmax = np.asarray(m.bounds[0], dtype=float), np.asarray(m.bounds[1], dtype=float)
        verts = np.asarray(m.vertices, dtype=np.float64)
        faces = np.asarray(m.faces, dtype=np.int64)
        if len(faces) == 0:
            continue
        v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
        cross = np.cross(v1 - v0, v2 - v0)
        areas = 0.5 * np.linalg.norm(cross, axis=1)
        keep = areas >= 1e-8
        if not np.any(keep):
            continue
        c_pts = (v0[keep] + v1[keep] + v2[keep]) / 3.0
        n_vecs = cross[keep] / np.maximum(2.0 * areas[keep][:, None], 1e-15)
        part_info.append((pname, bmin, bmax, c_pts, n_vecs))

    for i in range(len(part_info)):
        na, a_min, a_max, ca, na_vecs = part_info[i]
        for j in range(i + 1, len(part_info)):
            nb, b_min, b_max, cb, nb_vecs = part_info[j]
            # Check if 3D AABBs are within `min_clearance`
            gap_xyz = np.maximum(0.0, np.maximum(a_min - b_max, b_min - a_max))
            if float(np.max(gap_xyz)) > mc:
                continue
            # Check for closely-spaced parallel/antiparallel planar faces (< min_clearance)
            # Sample up to 600 representative centroids per part for fast O(1) audit
            step_a = max(1, len(ca) // 600)
            step_b = max(1, len(cb) // 600)
            ca_s, na_s = ca[::step_a], na_vecs[::step_a]
            cb_s, nb_s = cb[::step_b], nb_vecs[::step_b]

            # Restrict to faces inside the expanded intersection box of the two sub-parts
            ix0 = np.maximum(a_min, b_min) - mc
            ix1 = np.minimum(a_max, b_max) + mc
            ma = np.all((ca_s >= ix0) & (ca_s <= ix1), axis=1)
            mb = np.all((cb_s >= ix0) & (cb_s <= ix1), axis=1)
            if not (np.any(ma) and np.any(mb)):
                continue
            ca_f, na_f = ca_s[ma], na_s[ma]
            cb_f, nb_f = cb_s[mb], nb_s[mb]

            # Pairwise distance and normal alignment
            diffs = ca_f[:, None, :] - cb_f[None, :, :]
            dots = np.abs(np.einsum("ik,jk->ij", na_f, nb_f))
            # Perpendicular distance along na_f and lateral distance in plane
            n_dist = np.abs(np.einsum("ijk,ik->ij", diffs, na_f))
            euc = np.linalg.norm(diffs, axis=2)
            # Flag faces that are nearly parallel (|dot| > 0.99), within < min_clearance axially, and laterally close
            hit_mask = (dots > 0.99) & (n_dist < mc - 1e-5) & (euc < 0.04)
            if np.any(hit_mask):
                min_found = float(np.min(n_dist[hit_mask]))
                violations.append(
                    {
                        "part_a": na,
                        "part_b": nb,
                        "measured_clearance_m": round(min_found, 6),
                        "required_clearance_m": mc,
                    }
                )
                warnings.append(
                    f"Stacked CAD clearance < {mc * 1000:.1f} mm between {na!r} and {nb!r} "
                    f"(measured {min_found * 1000:.2f} mm; enforce >= {mc * 1000:.1f} mm axial clearance to prevent z-fighting)"
                )

    return {"min_clearance_m": mc, "violations": violations, "warnings": warnings}


def _write_scene_glb(named_meshes: dict[str, trimesh.Trimesh], out_glb: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_glb)), exist_ok=True)
    scene = trimesh.Scene()
    for part_name, mesh in named_meshes.items():
        scene.add_geometry(mesh, node_name=part_name, geom_name=part_name)
    scene.export(out_glb)


def export_cad_part(
    shape: Shape,
    out_dir: str | os.PathLike[str],
    name: str,
    *,
    export_step_file: bool = True,
    export_glb_file: bool = True,
    detail_tier: str | dict[str, Any] = "standard",
    linear_deflection: float | None = None,
    angular_deflection: float | None = None,
    max_tris: int | None = None,
    color: Any = None,
    metallic: float = 0.2,
    roughness: float = 0.45,
) -> dict[str, Any]:
    """Export a single build123d Shape (modeled in meters) to STEP + tier-calibrated watertight GLB."""
    tier_name, lin_def, ang_def, cap = _resolve_cad_params(
        detail_tier, linear_deflection, angular_deflection, max_tris
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    step_path = str(out_path / f"{name}.step") if export_step_file else None
    glb_path = str(out_path / f"{name}.glb") if export_glb_file else None

    if step_path:
        export_step(shape, step_path, unit=Unit.M)

    inspection: dict[str, Any] | None = None
    if glb_path:
        mesh = _shape_to_trimesh(
            shape,
            linear_deflection=lin_def,
            angular_deflection=ang_def,
            max_tris=cap,
            color=color,
            metallic=metallic,
            roughness=roughness,
        )
        _write_scene_glb({name: mesh}, glb_path)
        inspect_limit = max(ROBLOX_MAX_TRIS_PER_PART, cap) if cap > 0 else ROBLOX_MAX_TRIS_PER_PART
        inspection = inspect_mesh_file(glb_path, max_tris_per_part=inspect_limit)

    return {
        "name": name,
        "detail_tier": tier_name,
        "linear_deflection": lin_def,
        "angular_deflection": ang_def,
        "max_tris_cap": cap,
        "step": step_path,
        "glb": glb_path,
        "inspection": inspection,
    }


def export_cad_assembly(
    parts: dict[str, Shape | dict[str, Any]],
    out_dir: str | os.PathLike[str],
    name: str,
    *,
    export_step_file: bool = True,
    export_glb_file: bool = True,
    detail_tier: str | dict[str, Any] = "standard",
    linear_deflection: float | None = None,
    angular_deflection: float | None = None,
    max_tris: int | None = None,
) -> dict[str, Any]:
    """Export a named dict of build123d Shapes (modeled in meters) to STEP + tier-calibrated multi-node GLB."""
    tier_name, lin_def, ang_def, cap = _resolve_cad_params(
        detail_tier, linear_deflection, angular_deflection, max_tris
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    step_path = str(out_path / f"{name}.step") if export_step_file else None
    glb_path = str(out_path / f"{name}.glb") if export_glb_file else None

    labeled_shapes: list[Shape] = []
    named_meshes: dict[str, trimesh.Trimesh] = {}

    for part_name, entry in parts.items():
        if isinstance(entry, dict):
            shp = entry["shape"]
            color = entry.get("color")
            metallic = entry.get("metallic", 0.2)
            roughness = entry.get("roughness", 0.45)
            p_cap = entry.get("max_tris", cap)
        else:
            shp = entry
            color = None
            metallic = 0.2
            roughness = 0.45
            p_cap = cap

        shp.label = part_name
        labeled_shapes.append(shp)
        if glb_path:
            named_meshes[part_name] = _shape_to_trimesh(
                shp,
                linear_deflection=lin_def,
                angular_deflection=ang_def,
                max_tris=int(p_cap or 0),
                color=color,
                metallic=metallic,
                roughness=roughness,
            )

    if step_path:
        comp = Compound(children=labeled_shapes)
        comp.label = name
        export_step(comp, step_path, unit=Unit.M)

    inspection: dict[str, Any] | None = None
    if glb_path:
        _write_scene_glb(named_meshes, glb_path)
        inspect_limit = max(ROBLOX_MAX_TRIS_PER_PART, cap) if cap > 0 else ROBLOX_MAX_TRIS_PER_PART
        inspection = inspect_mesh_file(glb_path, max_tris_per_part=inspect_limit)

    return {
        "name": name,
        "detail_tier": tier_name,
        "linear_deflection": lin_def,
        "angular_deflection": ang_def,
        "max_tris_cap": cap,
        "step": step_path,
        "glb": glb_path,
        "part_count": len(parts),
        "inspection": inspection,
    }


def _collect_scene_meshes(loaded: trimesh.Trimesh | trimesh.Scene, convert_y_to_z: bool) -> list[tuple[str, trimesh.Trimesh]]:
    pairs: list[tuple[str, trimesh.Trimesh]] = []
    if isinstance(loaded, trimesh.Trimesh):
        m = loaded.copy()
        if convert_y_to_z:
            m.apply_transform(R_GLTF_TO_ZUP)
        pairs.append(("Mesh", m))
        return pairs

    for node_name in loaded.graph.nodes_geometry:
        xf, geom_name = loaded.graph.get(node_name)
        geom = loaded.geometry[geom_name].copy()
        geom.apply_transform(xf)
        if convert_y_to_z:
            geom.apply_transform(R_GLTF_TO_ZUP)
        pairs.append((str(node_name or geom_name), geom))
    return pairs


def inspect_mesh_file(path: str | os.PathLike[str], max_tris_per_part: int = ROBLOX_MAX_TRIS_PER_PART) -> dict[str, Any]:
    """Inspect a GLB/GLTF/STL/OBJ/PLY mesh for watertightness, tri budget, scale, and grounding."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Mesh not found: {p}")

    ext = p.suffix.lower()
    is_gltf = ext in (".glb", ".gltf")
    loaded = trimesh.load(str(p), force=None)
    meshes = _collect_scene_meshes(loaded, convert_y_to_z=is_gltf)

    if not meshes:
        raise ValueError(f"No mesh geometries found in {p}")

    errors: list[str] = []
    warnings: list[str] = []
    part_reports: list[dict[str, Any]] = []

    bmin = np.array([np.inf, np.inf, np.inf], dtype=float)
    bmax = np.array([-np.inf, -np.inf, -np.inf], dtype=float)
    total_tris = 0
    total_verts = 0
    all_watertight = True

    for part_name, m in meshes:
        tris = int(len(m.faces))
        verts = int(len(m.vertices))
        wt = bool(m.is_watertight)
        wc = bool(m.is_winding_consistent)
        vol = float(m.volume) if wt else None
        extents = [round(float(x), 5) for x in m.extents]
        hyg = check_mesh_hygiene(m, part_name=part_name)
        warnings.extend(hyg["warnings"])

        bmin = np.minimum(bmin, m.bounds[0])
        bmax = np.maximum(bmax, m.bounds[1])
        total_tris += tris
        total_verts += verts
        if not wt:
            all_watertight = False
            warnings.append(f"{part_name}: mesh is not watertight")
        if not wc:
            errors.append(f"{part_name}: inconsistent face winding")
        if tris > max_tris_per_part:
            errors.append(f"{part_name}: {tris} tris > Roblox limit {max_tris_per_part}")

        part_reports.append(
            {
                "name": part_name,
                "tris": tris,
                "verts": verts,
                "watertight": wt,
                "winding_consistent": wc,
                "euler_number": int(m.euler_number),
                "volume_m3": round(vol, 8) if vol is not None else None,
                "size_m": extents,
                "size_studs_sclib": [round(x * STUDS_PER_METER_SCLIB, 3) for x in extents],
                "degenerate_tris": hyg["degenerate_tris"],
                "coplanar_overlap_pairs": hyg["coplanar_overlap_pairs"],
            }
        )

    clearance_report = check_assembly_clearances(meshes, min_clearance=MIN_STACKED_PART_CLEARANCE_M)
    warnings.extend(clearance_report["warnings"])

    size_m = (bmax - bmin).tolist()
    ground_z = round(float(bmin[2]), 5)
    x_sym_offset = round(float(abs(bmin[0] + bmax[0])), 5)
    if abs(ground_z) > 0.002:
        warnings.append(f"lowest Z={ground_z} m (not resting on Z=0)")

    return {
        "pass": len(errors) == 0,
        "file": str(p.resolve()),
        "up_axis_evaluated": "Z-up (meters)",
        "errors": errors,
        "warnings": warnings,
        "clearances": clearance_report,
        "totals": {
            "parts": len(part_reports),
            "tris": total_tris,
            "verts": total_verts,
            "all_watertight": all_watertight,
            "bbox_min_m": [round(float(x), 5) for x in bmin],
            "bbox_max_m": [round(float(x), 5) for x in bmax],
            "size_m": [round(float(x), 5) for x in size_m],
            "size_studs_sclib": [round(float(x) * STUDS_PER_METER_SCLIB, 3) for x in size_m],
            "size_studs_metric": [round(float(x) / ROBLOX_METERS_PER_STUD, 3) for x in size_m],
            "ground_z_m": ground_z,
            "x_symmetry_offset_m": x_sym_offset,
        },
        "parts": part_reports,
    }


def step_to_glb(
    in_step: str,
    out_glb: str,
    *,
    detail_tier: str | dict[str, Any] = "standard",
    linear_deflection: float | None = None,
    angular_deflection: float | None = None,
    max_tris: int | None = None,
) -> dict[str, Any]:
    """Import a STEP file (build123d normalizes coordinates to mm) and export tier-calibrated 1:1 meter GLB."""
    tier_name, lin_def, ang_def, cap = _resolve_cad_params(
        detail_tier, linear_deflection, angular_deflection, max_tris
    )
    # STEP import is in mm, so scale linear deflection from meters -> mm for OpenCascade tessellation
    lin_mm = lin_def * 1000.0
    comp = import_step(in_step)
    solids = list(comp.solids())
    named_meshes: dict[str, trimesh.Trimesh] = {}

    if solids:
        for idx, solid in enumerate(solids):
            raw_name = (getattr(solid, "label", "") or "").strip()
            part_name = raw_name if raw_name and raw_name not in named_meshes else f"Solid_{idx:02d}"
            named_meshes[part_name] = _shape_to_trimesh(
                solid,
                linear_deflection=lin_mm,
                angular_deflection=ang_def,
                max_tris=cap,
                scale_factor=0.001,  # STEP import is in mm -> convert to meters
            )
    else:
        named_meshes["Part"] = _shape_to_trimesh(
            comp,
            linear_deflection=lin_mm,
            angular_deflection=ang_def,
            max_tris=cap,
            scale_factor=0.001,
        )

    _write_scene_glb(named_meshes, out_glb)
    inspect_limit = max(ROBLOX_MAX_TRIS_PER_PART, cap) if cap > 0 else ROBLOX_MAX_TRIS_PER_PART
    rep = inspect_mesh_file(out_glb, max_tris_per_part=inspect_limit)
    rep["detail_tier"] = tier_name
    rep["linear_deflection"] = lin_def
    rep["angular_deflection"] = ang_def
    rep["max_tris_cap"] = cap
    return rep


def _save_pymeshlab_output(ms: pymeshlab.MeshSet, in_path: str, out_path: str) -> None:
    out_ext = Path(out_path).suffix.lower()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if out_ext in (".glb", ".gltf"):
        with tempfile.TemporaryDirectory() as td:
            tmp_ply = os.path.join(td, "mesh.ply")
            ms.save_current_mesh(tmp_ply)
            mesh = trimesh.load(tmp_ply, force="mesh")
            if Path(in_path).suffix.lower() not in (".glb", ".gltf"):
                mesh.apply_transform(R_ZUP_TO_GLTF)
            _write_scene_glb({Path(out_path).stem: mesh}, out_path)
    else:
        ms.save_current_mesh(out_path)


def decimate_mesh(
    in_path: str,
    out_path: str,
    target_tris: int,
    preserve_topology: bool = True,
) -> dict[str, Any]:
    """Decimate a mesh with PyMeshLab Quadric Edge Collapse while keeping geometry clean."""
    before = inspect_mesh_file(in_path)
    ms = pymeshlab.MeshSet()
    ms.load_new_mesh(in_path)
    ms.meshing_decimation_quadric_edge_collapse(
        targetfacenum=int(target_tris),
        preservenormal=True,
        preserveboundary=True,
        preservetopology=bool(preserve_topology),
        planarquadric=True,
    )
    _save_pymeshlab_output(ms, in_path, out_path)
    after = inspect_mesh_file(out_path)
    return {"before_tris": before["totals"]["tris"], "after_tris": after["totals"]["tris"], "after": after}


def repair_mesh(in_path: str, out_path: str) -> dict[str, Any]:
    """Clean duplicate/degenerate geometry, close holes, and orient faces outward."""
    before = inspect_mesh_file(in_path)
    ms = pymeshlab.MeshSet()
    ms.load_new_mesh(in_path)
    ms.meshing_remove_duplicate_vertices()
    ms.meshing_remove_duplicate_faces()
    ms.meshing_repair_non_manifold_edges()
    ms.meshing_repair_non_manifold_vertices()
    try:
        ms.meshing_close_holes(maxholesize=30)
    except Exception:
        pass
    try:
        ms.meshing_re_orient_faces_coherently()
    except Exception:
        pass
    _save_pymeshlab_output(ms, in_path, out_path)
    after = inspect_mesh_file(out_path)
    return {"before": before["totals"], "after": after}


# ---------------------------------------------------------------------------
# Blender Import & B-Rep Planar-Face Shading Hygiene Helpers (Lazy bpy Import)
# ---------------------------------------------------------------------------

def _bmesh_island_signed_volume(faces_list: list[Any]) -> float:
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


def _ensure_bmesh_outward(bm: Any) -> None:
    import bmesh

    bm.faces.ensure_lookup_table()
    if not bm.faces:
        return
    visited: set[int] = set()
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
        if any(len(e.link_faces) < 2 for cf in comp for e in cf.edges):
            continue
        if _bmesh_island_signed_volume(comp) < -1e-11:
            bmesh.ops.reverse_faces(bm, faces=comp)
    bm.normal_update()


def apply_cad_shading_hygiene(
    ob: Any,
    *,
    sharp_angle_deg: float = 30.0,
    planar_crease_deg: float = 8.0,
    use_weighted_normals: bool = True,
    edge_split_fallback: bool = False,
    weld_tol: float = 1e-5,
) -> Any:
    """Apply crisp flat-vs-curved B-Rep shading hygiene to an imported CAD Mesh object in Blender.

    Eliminates spiky Delaunay starburst shading across flat planar hubs, drilled brake rotors,
    and chamfered flanges while keeping curved barrels/fillets butter-smooth and watertight:
      1. Welds vertices (`weld_tol`), strips degenerate zero-area faces (`area < 1e-9`), and
         orients every closed island outward via signed volume.
      2. Marks sharp B-Rep creases at `sharp_angle_deg` (`30 deg` default) via Blender 5.x
         `Mesh.set_sharp_from_angle`, PLUS detects multi-triangle coplanar B-Rep planar patches
         (e.g. flat wheel hubs & drilled brake rotor faces) and marks their boundary edges
         sharp whenever the adjacent face turns by `>= planar_crease_deg` (`8 deg`) so angled
         spokes or tangent fillets never smear smooth shading across flat Delaunay triangles!
      3. Bakes Blender's `WEIGHTED_NORMAL` (`FACE_AREA_WITH_ANGLE`, `keep_sharp=True`) custom
         split normals (or optional `EDGE_SPLIT`) directly onto `ob.data`.
    """
    import bmesh
    import bpy

    if ob is None or ob.type != "MESH" or ob.data is None:
        return ob

    if bpy.context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass

    sharp_rad = math.radians(max(5.0, min(89.0, float(sharp_angle_deg))))
    planar_rad = math.radians(max(1.0, min(float(sharp_angle_deg), float(planar_crease_deg))))
    coplanar_cos = math.cos(math.radians(0.6))

    # 1. Pre-clean welded topology, outward normals, and B-Rep sharp creases (angle + planar-patch boundaries)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=float(weld_tol))
    bad_faces = [f for f in bm.faces if f.calc_area() < 1e-9]
    if bad_faces:
        bmesh.ops.delete(bm, geom=bad_faces, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    _ensure_bmesh_outward(bm)
    bm.faces.ensure_lookup_table()

    # Identify multi-triangle coplanar B-Rep planar patches (e.g. flat rotor faces, wheel hubs, flanges)
    face_patch_id: list[int] = [-1] * len(bm.faces)
    patch_is_planar: list[bool] = []
    for f in bm.faces:
        if face_patch_id[f.index] >= 0:
            continue
        pid = len(patch_is_planar)
        ref_n = f.normal.copy()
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
                if face_patch_id[nf.index] < 0 and nf.normal.dot(ref_n) >= coplanar_cos:
                    face_patch_id[nf.index] = pid
                    stack.append(nf)
        # A true B-Rep planar cap/flange/box face (NOT a 2-triangle vertical strip of a tessellated cylinder!):
        # - Either >= 3 coplanar triangles (true polygon/disc/hub/rotor face), OR
        # - A 2-triangle rectangular quad whose boundary edges meet neighbors at real hard creases (>= sharp_rad),
        #   preventing tessellated cylinder wall strips (2 coplanar tris meeting neighbors at 8..25 deg) from turning flat-faceted!
        total_area = sum(pf.calc_area() for pf in patch_faces)
        if len(patch_faces) >= 3 and total_area >= 1e-5:
            is_planar = True
        elif len(patch_faces) == 2 and total_area >= 1e-5:
            p_set = set(patch_faces)
            b_angles = [
                e.calc_face_angle(0.0)
                for pf in patch_faces
                for e in pf.edges
                if len(e.link_faces) == 2 and not (e.link_faces[0] in p_set and e.link_faces[1] in p_set)
            ]
            # True flat box/flange wall has hard creases on >= 75% of its perimeter (cylinder strip has 2 smooth vertical edges < sharp_rad!)
            hard_cnt = sum(1 for a in b_angles if a >= sharp_rad * 0.92)
            is_planar = bool(b_angles) and (hard_cnt / len(b_angles) >= 0.75)
        else:
            is_planar = False
        patch_is_planar.append(is_planar)

    for f in bm.faces:
        # Flat B-Rep planar patches get exact planar normals (f.smooth = False -> ZERO Delaunay starburst bleed!),
        # while all curved cylinders, barrels, tori, and fillets stay butter-smooth (f.smooth = True)!
        f.smooth = not patch_is_planar[face_patch_id[f.index]]
    for e in bm.edges:
        if len(e.link_faces) != 2:
            e.smooth = False
            continue
        ang = e.calc_face_angle(0.0)
        f0, f1 = e.link_faces[0], e.link_faces[1]
        p0, p1 = face_patch_id[f0.index], face_patch_id[f1.index]
        on_planar_boundary = (p0 != p1) and (patch_is_planar[p0] or patch_is_planar[p1])
        if ang >= sharp_rad or (on_planar_boundary and ang >= planar_rad):
            e.smooth = False
        else:
            e.smooth = True

    bm.to_mesh(ob.data)
    bm.free()

    me = ob.data
    if len(me.polygons) == 0:
        me.update()
        return ob

    # Preserve per-face planar flat shading + sharp_edge attribute (do NOT overwrite flat planar faces back to smooth!)
    if "sharp_edge" not in me.attributes:
        try:
            me.set_sharp_from_angle(angle=sharp_rad)
        except AttributeError:
            pass
    me.update()

    # 3. Bake Weighted Normal (`FACE_AREA_WITH_ANGLE`, `keep_sharp=True`) or optional EdgeSplit
    if use_weighted_normals or edge_split_fallback:
        temp_linked = False
        if ob.name not in bpy.context.scene.collection.objects and not ob.users_collection:
            bpy.context.scene.collection.objects.link(ob)
            temp_linked = True
        try:
            if edge_split_fallback:
                mod = ob.modifiers.new("VF_CAD_EdgeSplit", "EDGE_SPLIT")
                mod.use_edge_angle = True
                mod.split_angle = sharp_rad
                mod.use_edge_sharp = True
            else:
                mod = ob.modifiers.new("VF_CAD_WeightedNormal", "WEIGHTED_NORMAL")
                mod.mode = "FACE_AREA_WITH_ANGLE"
                mod.weight = 50
                mod.keep_sharp = True
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            ev = ob.evaluated_get(dg)
            new_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
            ob.modifiers.remove(mod)
            old_me = ob.data
            old_name = old_me.name
            ob.data = new_me
            if old_me.users == 0:
                bpy.data.meshes.remove(old_me)
            new_me.name = old_name
            new_me.update()
        finally:
            if temp_linked and ob.name in bpy.context.scene.collection.objects:
                bpy.context.scene.collection.objects.unlink(ob)

    ob["vf_cad_source"] = True
    ob["vf_cad_sharp_angle_deg"] = float(sharp_angle_deg)
    ob["vf_cad_weighted_normals"] = bool(use_weighted_normals and not edge_split_fallback)
    return ob


def import_cad_glb(
    glb_path: str | os.PathLike[str],
    col: Any,
    name: str | None = None,
    *,
    location: Sequence[float] = (0.0, 0.0, 0.0),
    rot_euler: Sequence[float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    mats: Sequence[Any] | None = None,
    sharp_angle_deg: float = 30.0,
    use_weighted_normals: bool = True,
    edge_split_fallback: bool = False,
    auto_uv: bool = True,
    join_parts: bool = False,
    asset_set: str = "cad_hardware",
) -> list[Any]:
    """Import a `cad_bridge.py` 1:1m GLB into Blender with crisp B-Rep flat-vs-curved shading hygiene.

    Applies node & placement transforms cleanly (`scale=(1,1,1)` baked into geometry), runs
    `apply_cad_shading_hygiene` (`set_sharp_from_angle(30 deg)` + `WEIGHTED_NORMAL`), performs
    optional UV smart-project + clamp-before-nudge hygiene, and tags `vf_cad_source=True`.

    Multi-material stacked CAD parts (e.g. forged wheel hub + drilled brake rotor + caliper)
    should maintain `>= 2 mm` (`MIN_STACKED_PART_CLEARANCE_M`) axial clearance between sub-parts.
    """
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    p = Path(glb_path)
    if not p.is_file():
        raise FileNotFoundError(f"CAD GLB not found: {p}")

    if bpy.context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass

    before = set(bpy.data.objects)
    _sc = bpy.context.scene
    _prev_sl = float(_sc.unit_settings.scale_length)
    _sc.unit_settings.scale_length = 1.0
    try:
        bpy.ops.import_scene.gltf(filepath=str(p))
    finally:
        _sc.unit_settings.scale_length = _prev_sl
    bpy.context.view_layer.update()
    imported = [o for o in bpy.data.objects if o not in before]
    mesh_obs = [o for o in imported if o.type == "MESH" and o.data is not None]
    non_mesh = [o for o in imported if o not in mesh_obs]

    rot_m = (
        Matrix.Rotation(float(rot_euler[2]), 4, "Z")
        @ Matrix.Rotation(float(rot_euler[1]), 4, "Y")
        @ Matrix.Rotation(float(rot_euler[0]), 4, "X")
    )
    xf_place = Matrix.Translation(Vector(location)) @ rot_m @ Matrix.Scale(float(scale), 4)

    base_name = name or p.stem
    out_obs: list[Any] = []

    if join_parts and len(mesh_obs) > 1:
        bm_all = bmesh.new()
        mat_list: list[Any] = list(mats) if mats else []
        for idx_m, src_ob in enumerate(mesh_obs):
            bm_tmp = bmesh.new()
            bm_tmp.from_mesh(src_ob.data)
            bmesh.ops.transform(bm_tmp, matrix=xf_place @ src_ob.matrix_world, verts=list(bm_tmp.verts))
            vmap = {v: bm_all.verts.new(v.co) for v in bm_tmp.verts}
            for f in bm_tmp.faces:
                nf = bm_all.faces.new([vmap[v] for v in f.verts])
                nf.material_index = min(idx_m, len(mat_list) - 1) if mat_list else 0
            bm_tmp.free()
        me_j = bpy.data.meshes.new(base_name)
        bm_all.to_mesh(me_j)
        bm_all.free()
        for mt in mat_list:
            if mt is not None:
                me_j.materials.append(mt)
        ob_j = bpy.data.objects.new(base_name, me_j)
        col.objects.link(ob_j)
        out_obs.append(ob_j)
        for src_ob in mesh_obs:
            src_me = src_ob.data
            bpy.data.objects.remove(src_ob, do_unlink=True)
            if src_me is not None and src_me.users == 0:
                bpy.data.meshes.remove(src_me)
    else:
        for idx_m, src_ob in enumerate(mesh_obs):
            xf_full = xf_place @ src_ob.matrix_world
            bm_tmp = bmesh.new()
            bm_tmp.from_mesh(src_ob.data)
            bmesh.ops.transform(bm_tmp, matrix=xf_full, verts=list(bm_tmp.verts))
            me_clean = bpy.data.meshes.new(
                base_name if len(mesh_obs) == 1 else f"{base_name}_{src_ob.name}"
            )
            bm_tmp.to_mesh(me_clean)
            bm_tmp.free()
            if mats:
                for mt in mats:
                    if mt is not None:
                        me_clean.materials.append(mt)
            else:
                for mt in src_ob.data.materials:
                    me_clean.materials.append(mt)
            ob_clean = bpy.data.objects.new(me_clean.name, me_clean)
            col.objects.link(ob_clean)
            out_obs.append(ob_clean)

            src_me = src_ob.data
            bpy.data.objects.remove(src_ob, do_unlink=True)
            if src_me is not None and src_me.users == 0:
                bpy.data.meshes.remove(src_me)

    for eo in non_mesh:
        bpy.data.objects.remove(eo, do_unlink=True)

    # Apply UV hygiene (before split-normal baking!) and then B-Rep flat-vs-curved shading hygiene
    bpy.context.view_layer.update()
    for ob in out_obs:
        if auto_uv and len(ob.data.polygons) > 0:
            uv_l = ob.data.uv_layers.get("UVMap") or ob.data.uv_layers.new(name="UVMap")
            ob.data.uv_layers.active = uv_l
            for o in list(bpy.context.view_layer.objects):
                if o is not None:
                    o.select_set(False)
            ob.select_set(True)
            bpy.context.view_layer.objects.active = ob
            try:
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
                bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.012)
                bpy.ops.object.mode_set(mode="OBJECT")
            finally:
                if bpy.context.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                ob.select_set(False)
            # Clamp UVs to [0.001, 0.999]
            for uvd in uv_l.data:
                uvd.uv.x = min(0.999, max(0.001, float(uvd.uv.x)))
                uvd.uv.y = min(0.999, max(0.001, float(uvd.uv.y)))

        apply_cad_shading_hygiene(
            ob,
            sharp_angle_deg=sharp_angle_deg,
            use_weighted_normals=use_weighted_normals,
            edge_split_fallback=edge_split_fallback,
        )
        ob["vf_asset_set"] = str(asset_set)
        ob["vf_detail_class"] = "cad_hardware"

    return out_obs


def clean_cad_quads_bmesh(
    bm: Any,
    *,
    max_face_angle_deg: float = 10.0,
    max_shape_angle_deg: float = 35.0,
    sharp_angle_deg: float = 28.0,
) -> int:
    """Join aligned coplanar/smooth CAD triangle pairs into clean symmetric quads while preserving sharp creases."""
    import bmesh  # type: ignore

    sharp_rad = math.radians(float(sharp_angle_deg))
    for e in bm.edges:
        if len(e.link_faces) == 2 and float(e.calc_face_angle(0.0)) >= sharp_rad:
            e.smooth = False
    tris = [f for f in bm.faces if len(f.verts) == 3]
    if not tris:
        return 0
    before = len(bm.faces)
    bmesh.ops.join_triangles(
        bm,
        faces=tris,
        cmp_seam=True,
        cmp_sharp=True,
        cmp_uvs=False,
        cmp_vcols=False,
        cmp_materials=True,
        angle_face_threshold=math.radians(float(max_face_angle_deg)),
        angle_shape_threshold=math.radians(float(max_shape_angle_deg)),
    )
    return max(0, before - len(bm.faces))


def audit_trimesh_topology_hygiene(
    mesh: Any,
    *,
    starburst_valence: int = 9,
    min_sliver_angle_deg: float = 4.5,
    max_sliver_aspect: float = 15.0,
) -> dict[str, Any]:
    """Pure-Python trimesh pre-assembly CAD topology audit (detects Steiner poles & needle slivers BEFORE Blender!)."""
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    n_f = len(faces)
    n_v = len(verts)
    if n_f == 0 or n_v == 0:
        return {"starburst_poles": 0, "sliver_tris": 0, "sliver_pct": 0.0, "max_valence": 0, "pole_indices": []}

    # Face normals & areas
    v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    e01, e12, e20 = v1 - v0, v2 - v1, v0 - v2
    cross = np.cross(e01, -e20)
    dbl_a = np.linalg.norm(cross, axis=1)
    areas = 0.5 * dbl_a
    norms = cross / np.maximum(dbl_a[:, None], 1e-15)

    # Vertex valence + incident face normal spread (flat cap hubs excluded!)
    edges_u = np.asarray(mesh.edges_unique, dtype=np.int64)
    val = np.bincount(edges_u.ravel(), minlength=n_v)
    max_val = int(val.max()) if n_v else 0
    cand_v = np.nonzero(val >= starburst_valence)[0]
    pole_indices: list[int] = []
    if len(cand_v) > 0:
        cand_set = set(int(i) for i in cand_v)
        v_faces: dict[int, list[int]] = {i: [] for i in cand_set}
        for fi, (a, b, c) in enumerate(faces):
            if int(a) in v_faces:
                v_faces[int(a)].append(fi)
            if int(b) in v_faces:
                v_faces[int(b)].append(fi)
            if int(c) in v_faces:
                v_faces[int(c)].append(fi)
        cos_flat = math.cos(math.radians(5.0))
        for vi, flist in v_faces.items():
            if len(flist) < starburst_valence - 1:
                continue
            fn = norms[flist]
            dots = fn @ fn[0]
            if float(dots.min()) < cos_flat:
                pole_indices.append(vi)

    # Needle sliver triangles
    l0 = np.linalg.norm(e01, axis=1)
    l1 = np.linalg.norm(e12, axis=1)
    l2 = np.linalg.norm(e20, axis=1)
    max_e = np.maximum(l0, np.maximum(l1, l2))
    alt = np.where(max_e > 1e-12, 2.0 * areas / np.maximum(max_e, 1e-12), 0.0)
    aspect = np.where(alt > 1e-12, max_e / np.maximum(alt, 1e-12), 0.0)
    c0 = np.clip(np.sum(e01 * (-e20), axis=1) / np.maximum(l0 * l2, 1e-15), -1.0, 1.0)
    c1 = np.clip(np.sum((-e01) * e12, axis=1) / np.maximum(l0 * l1, 1e-15), -1.0, 1.0)
    c2 = np.clip(np.sum((-e12) * e20, axis=1) / np.maximum(l1 * l2, 1e-15), -1.0, 1.0)
    min_ang = np.degrees(np.arccos(np.maximum(c0, np.maximum(c1, c2))))
    sliver_mask = (areas >= 1e-8) & (aspect > max_sliver_aspect) & (min_ang < min_sliver_angle_deg)
    sliver_tris = int(np.sum(sliver_mask))

    return {
        "starburst_poles": len(pole_indices),
        "sliver_tris": sliver_tris,
        "sliver_pct": round(100.0 * sliver_tris / max(1, n_f), 2),
        "max_valence": max_val,
        "pole_indices": pole_indices[:64],
    }


def render_cad_preview_sheet(
    mesh_items: Sequence[tuple[str, str | os.PathLike[str] | Any]],
    out_png: str | os.PathLike[str],
    *,
    tile_w: int = 560,
    tile_h: int = 380,
    cols: int = 4,
) -> dict[str, Any]:
    """Headless `build123d` pre-assembly Clay + Wireframe + Pole-Highlight preview sheet (zero Blender startup!).

    Renders every CAD part from a 3/4 isometric clay view with wireframe edges and red dots on
    curved Steiner starburst poles (`valence >= 9`) so warped Delaunay tessellation is caught immediately.
    """
    from PIL import Image, ImageDraw, ImageFont

    items = list(mesh_items)
    if not items:
        return {"out_png": "", "parts": {}}

    n = len(items)
    cols = max(1, min(int(cols), n))
    rows = (n + cols - 1) // cols
    pad = 12
    hdr = 30
    cw = cols * tile_w + (cols + 1) * pad
    ch = rows * (tile_h + hdr) + (rows + 1) * pad
    canvas = Image.new("RGB", (cw, ch), (22, 26, 34))
    draw = ImageDraw.Draw(canvas)
    try:
        fnt = ImageFont.truetype("arialbd.ttf", 14)
    except Exception:
        fnt = ImageFont.load_default()

    # Fixed 3/4 view basis (Z-up in CAD coords -> view from front-left-above)
    fwd = np.array([0.62, -0.66, -0.42], dtype=np.float64)
    fwd /= np.linalg.norm(fwd)
    up_w = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(fwd, up_w)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    light_d = np.array([-0.45, -0.35, 0.82], dtype=np.float64)
    light_d /= np.linalg.norm(light_d)

    summary: dict[str, Any] = {}
    for idx, (label, src) in enumerate(items):
        if isinstance(src, (str, os.PathLike)):
            m = trimesh.load(str(src), force="mesh", process=True)
            if str(src).lower().endswith((".glb", ".gltf")):
                m.apply_transform(R_GLTF_TO_ZUP)
        else:
            m = src

        hyg = audit_trimesh_topology_hygiene(m)
        summary[label] = {**hyg, "tris": int(len(m.faces)), "watertight": bool(m.is_watertight)}

        verts = np.asarray(m.vertices, dtype=np.float64)
        faces = np.asarray(m.faces, dtype=np.int64)
        tile = Image.new("RGB", (tile_w, tile_h), (48, 52, 60))
        td = ImageDraw.Draw(tile)
        if len(verts) > 0 and len(faces) > 0:
            ctr = 0.5 * (verts.min(axis=0) + verts.max(axis=0))
            vp = verts - ctr[None, :]
            px = vp @ right
            py = vp @ up
            pz = vp @ fwd
            span = max(float(px.max() - px.min()), float(py.max() - py.min()), 1e-6)
            sc_f = min((tile_w - 36) / max(float(px.max() - px.min()), 1e-6), (tile_h - 36) / max(float(py.max() - py.min()), 1e-6))
            sx = tile_w * 0.5 + (px - 0.5 * (px.max() + px.min())) * sc_f
            sy = tile_h * 0.5 - (py - 0.5 * (py.max() + py.min())) * sc_f

            # Painter's algorithm sorted back-to-front with clay shading + wireframe outline
            v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
            fn = np.cross(v1 - v0, v2 - v0)
            fl = np.linalg.norm(fn, axis=1, keepdims=True)
            fn = fn / np.maximum(fl, 1e-15)
            f_z = (pz[faces[:, 0]] + pz[faces[:, 1]] + pz[faces[:, 2]]) / 3.0
            # Backface cull (facing camera: dot(fn, -fwd) > -0.05)
            facing = (fn @ (-fwd)) > -0.05
            order = np.argsort(f_z)[::-1]  # farthest first (largest +fwd depth first)
            ndotl = np.clip(fn @ light_d, 0.0, 1.0)
            ndotv = np.clip(fn @ (-fwd), 0.0, 1.0)
            shade = np.clip(0.28 + 0.52 * ndotl + 0.22 * ndotv, 0.0, 1.0)

            for fi in order:
                if not facing[fi]:
                    continue
                i0, i1, i2 = int(faces[fi, 0]), int(faces[fi, 1]), int(faces[fi, 2])
                c = int(round(shade[fi] * 228))
                td.polygon(
                    [(float(sx[i0]), float(sy[i0])), (float(sx[i1]), float(sy[i1])), (float(sx[i2]), float(sy[i2]))],
                    fill=(c, c, min(255, c + 4)),
                    outline=(42, 48, 58),
                )
            # Highlight starburst Steiner poles in bright red!
            for pi in hyg["pole_indices"]:
                x_p, y_p = float(sx[pi]), float(sy[pi])
                td.ellipse([x_p - 4, y_p - 4, x_p + 4, y_p + 4], fill=(245, 55, 55), outline=(255, 255, 255))

        ci, ri = idx % cols, idx // cols
        x0 = pad + ci * (tile_w + pad)
        y0 = pad + ri * (tile_h + hdr + pad)
        bad = hyg["starburst_poles"] > 2 or (hyg["sliver_tris"] >= 22 and hyg["sliver_pct"] > 3.0)
        hcol = (120, 32, 36) if bad else (30, 42, 58)
        draw.rectangle([x0, y0, x0 + tile_w, y0 + hdr], fill=hcol)
        tag = f"{label} | {len(faces):,}t | poles:{hyg['starburst_poles']} sliv:{hyg['sliver_tris']}"
        draw.text((x0 + 8, y0 + 7), tag, fill=(240, 244, 248), font=fnt)
        canvas.paste(tile, (x0, y0 + hdr))

    out_p = Path(out_png).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, format="PNG")
    return {"out_png": str(out_p), "parts": summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Velum Forge B-Rep CAD & Mesh QA Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect GLB/GLTF/STL/OBJ/PLY mesh metrics & Roblox budgets")
    p_ins.add_argument("mesh_path")
    p_ins.add_argument("--max-tris", type=int, default=ROBLOX_MAX_TRIS_PER_PART)
    p_ins.add_argument("--json", action="store_true")

    p_step = sub.add_parser("step-to-glb", help="Convert a STEP CAD assembly to 1:1 meter watertight GLB")
    p_step.add_argument("in_step")
    p_step.add_argument("out_glb")
    p_step.add_argument("--detail-tier", choices=["low", "standard", "high", "ultra", "off"], default="standard")
    p_step.add_argument("--linear-deflection", type=float, default=None)
    p_step.add_argument("--angular-deflection", type=float, default=None)
    p_step.add_argument("--max-tris", type=int, default=None)

    p_dec = sub.add_parser("decimate", help="Decimate mesh via Quadric Edge Collapse to target triangle budget")
    p_dec.add_argument("in_path")
    p_dec.add_argument("out_path")
    p_dec.add_argument("--target-tris", type=int, required=True)
    p_dec.add_argument("--no-preserve-topology", action="store_true")

    p_rep = sub.add_parser("repair", help="Repair duplicate/non-manifold faces and re-orient normals")
    p_rep.add_argument("in_path")
    p_rep.add_argument("out_path")

    args = parser.parse_args(argv)

    if args.cmd == "inspect":
        rep = inspect_mesh_file(args.mesh_path, max_tris_per_part=args.max_tris)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            t = rep["totals"]
            status = "PASS" if rep["pass"] else "FAIL"
            print(
                f"[{status}] {rep['file']}\n"
                f"  parts={t['parts']} tris={t['tris']:,} verts={t['verts']:,} watertight={t['all_watertight']}\n"
                f"  size(m)={t['size_m']} studs(3/m)={t['size_studs_sclib']} ground_z={t['ground_z_m']}m"
            )
            for part in rep["parts"]:
                print(
                    f"  - {part['name']}: {part['tris']:,} tris | wt={part['watertight']} | "
                    f"size_m={part['size_m']}"
                )
            for err in rep["errors"]:
                print(f"  ERROR: {err}", file=sys.stderr)
            for warn in rep["warnings"]:
                print(f"  WARN:  {warn}", file=sys.stderr)
        return 0 if rep["pass"] else 1

    if args.cmd == "step-to-glb":
        rep = step_to_glb(
            args.in_step,
            args.out_glb,
            detail_tier=args.detail_tier,
            linear_deflection=args.linear_deflection,
            angular_deflection=args.angular_deflection,
            max_tris=args.max_tris,
        )
        print(json.dumps(rep, indent=2))
        return 0 if rep["pass"] else 1

    if args.cmd == "decimate":
        res = decimate_mesh(
            args.in_path,
            args.out_path,
            target_tris=args.target_tris,
            preserve_topology=not args.no_preserve_topology,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["after"]["pass"] else 1

    if args.cmd == "repair":
        res = repair_mesh(args.in_path, args.out_path)
        print(json.dumps(res, indent=2))
        return 0 if res["after"]["pass"] else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

