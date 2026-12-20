"""Zero-Overhead Lazy Semantic Zone Diagnostics for `vflib._integrity`."""
from __future__ import annotations

import json
from collections import Counter
from typing import Any, Sequence

from ._common import _import_vflib_sibling, bpy

VF_ZONE_LAYER = "vf_zone_id"
VF_ZONE_NAMES_PROP = "vf_zone_names"
VF_ZONE_NAMES_LEGACY_PROP = "vf_zone_table"

_SUBPART_ROLE_ID_TO_NAME: dict[int, str] = {
    0: "primary_host",
    1: "fastened_hardware",
    2: "wrapped_collar",
    3: "tucked_trim",
}


def get_scene_scale_factor(scene: Any = None) -> float:
    """Return active `vf_scene_scale` (`4.0` on scaled building `.blend`s, `1.0` otherwise)."""
    core_mod = _import_vflib_sibling("core")
    if core_mod is not None and hasattr(core_mod, "get_scene_scale"):
        try:
            s = float(core_mod.get_scene_scale(scene) or 1.0)
            if s > 1e-6:
                return s
        except Exception:
            pass
    sc = scene
    if sc is None and bpy is not None:
        sc = getattr(bpy.context, "scene", None)
    if sc is not None and hasattr(sc, "get"):
        try:
            s = float(sc.get("vf_scene_scale", 1.0) or 1.0)
            if s > 1e-6:
                return s
        except (TypeError, ValueError):
            pass
    return 1.0


def parse_obj_zone_names(ob: Any) -> dict[int, str]:
    """Lazily decode `ob['vf_zone_names']` (fallback `vf_zone_table`) -> `{int_id: zone_name}`."""
    if ob is None or not hasattr(ob, "get"):
        return {}
    raw = ob.get(VF_ZONE_NAMES_PROP)
    if raw is None:
        raw = ob.get(VF_ZONE_NAMES_LEGACY_PROP)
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
        if kid > 0 and str(v or "").strip():
            out[kid] = str(v).strip()
    return out


def resolve_zone_label(
    ob: Any,
    zone_id: int,
    zone_map: dict[int, str] | None = None,
    *,
    subpart_role_code: int = 0,
    mat_index: int = -1,
) -> str:
    """Resolve semantic zone label with zero-breakage fallback chain for legacy untagged meshes."""
    zid = int(zone_id or 0)
    zmap = zone_map if zone_map is not None else parse_obj_zone_names(ob)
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


def dominant_zone_for_faces(
    ob: Any,
    bm: Any,
    faces: Sequence[Any],
    *,
    zone_map: dict[int, str] | None = None,
) -> tuple[int, str]:
    """Return `(dominant_zone_id, zone_label)` for a non-empty list of BMesh faces."""
    if not faces:
        return 0, resolve_zone_label(ob, 0, zone_map)
    zlay = bm.faces.layers.int.get(VF_ZONE_LAYER) if bm is not None else None
    rlay = bm.faces.layers.int.get("vf_subpart_role") if bm is not None else None
    zcounts: Counter[int] = Counter()
    rcounts: Counter[int] = Counter()
    mcounts: Counter[int] = Counter()
    for f in faces:
        if f is None or not getattr(f, "is_valid", True):
            continue
        if zlay is not None:
            zid = int(f[zlay])
            if zid > 0:
                zcounts[zid] += 1
        if rlay is not None:
            rc = int(f[rlay])
            if rc > 0:
                rcounts[rc] += 1
        mcounts[int(getattr(f, "material_index", -1))] += 1
    dom_zid = zcounts.most_common(1)[0][0] if zcounts else 0
    dom_rc = rcounts.most_common(1)[0][0] if rcounts else 0
    dom_mat = mcounts.most_common(1)[0][0] if mcounts else -1
    return dom_zid, resolve_zone_label(ob, dom_zid, zone_map, subpart_role_code=dom_rc, mat_index=dom_mat)


def world_pt_to_mm(pt: Any, *, scene_scale: float | None = None) -> list[float]:
    """Convert a Blender-unit 3D world point to physical `1:1 m` millimeters (`[x, y, z]`)."""
    scale = float(scene_scale) if (scene_scale is not None and float(scene_scale) > 1e-6) else get_scene_scale_factor()
    fac = 1000.0 / scale
    if hasattr(pt, "x"):
        return [round(float(pt.x) * fac, 2), round(float(pt.y) * fac, 2), round(float(pt.z) * fac, 2)]
    return [round(float(pt[0]) * fac, 2), round(float(pt[1]) * fac, 2), round(float(pt[2]) * fac, 2)]


def format_zone_tag(zone_name: str, centroid_mm: Sequence[float] | None = None) -> str:
    """Format compact inline provenance suffix appended to violation strings."""
    if centroid_mm is not None and len(centroid_mm) >= 3:
        return f" [zone={zone_name} @ ({centroid_mm[0]:.1f}, {centroid_mm[1]:.1f}, {centroid_mm[2]:.1f})mm]"
    return f" [zone={zone_name}]"


def make_diagnostic_record(
    *,
    audit: str,
    severity: str,
    obj_name: str,
    zone: str,
    zone_ids: Sequence[int] = (),
    count: int = 1,
    centroid_mm: Sequence[float] | None = None,
    bbox_mm: Sequence[float] | None = None,
    detail: str = "",
) -> dict[str, Any]:
    """Construct canonical `qa_report['diagnostics']` entry."""
    rec: dict[str, Any] = {
        "audit": str(audit),
        "severity": str(severity),
        "object": str(obj_name),
        "zone": str(zone),
        "zone_ids": [int(z) for z in zone_ids],
        "count": int(count),
        "detail": str(detail),
    }
    if centroid_mm is not None and len(centroid_mm) >= 3:
        rec["centroid_mm"] = [round(float(centroid_mm[0]), 2), round(float(centroid_mm[1]), 2), round(float(centroid_mm[2]), 2)]
    if bbox_mm is not None and len(bbox_mm) >= 6:
        rec["bbox_mm"] = [round(float(v), 2) for v in bbox_mm[:6]]
    return rec


_ACTIVE_DIAGNOSTICS_SINK: list[dict[str, Any]] | None = None


def begin_diagnostics_collection(sink: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Attach a structured diagnostics sink list for the active `qa_check.run` session."""
    global _ACTIVE_DIAGNOSTICS_SINK
    prev = _ACTIVE_DIAGNOSTICS_SINK
    _ACTIVE_DIAGNOSTICS_SINK = sink
    return prev


def end_diagnostics_collection(prev: list[dict[str, Any]] | None = None) -> None:
    """Restore previous diagnostics sink after `qa_check.run` completes."""
    global _ACTIVE_DIAGNOSTICS_SINK
    _ACTIVE_DIAGNOSTICS_SINK = prev


def emit_diagnostic(
    *,
    audit: str,
    severity: str = "error",
    obj_name: str,
    zone: str,
    zone_ids: Sequence[int] = (),
    count: int = 1,
    centroid_mm: Sequence[float] | None = None,
    bbox_mm: Sequence[float] | None = None,
    detail: str = "",
) -> dict[str, Any]:
    """Emit a structured `qa_report['diagnostics']` record into the active sink (O(0) if no sink active)."""
    rec = make_diagnostic_record(
        audit=audit,
        severity=severity,
        obj_name=obj_name,
        zone=zone,
        zone_ids=zone_ids,
        count=count,
        centroid_mm=centroid_mm,
        bbox_mm=bbox_mm,
        detail=detail,
    )
    if _ACTIVE_DIAGNOSTICS_SINK is not None:
        _ACTIVE_DIAGNOSTICS_SINK.append(rec)
    return rec


def faces_world_centroid_and_bbox_mm(
    faces: Sequence[Any],
    *,
    scene_scale: float | None = None,
) -> tuple[list[float] | None, list[float] | None]:
    """Compute physical `1:1 m` mm centroid & bbox for a list of world-space BMesh faces."""
    if not faces:
        return None, None
    scale = float(scene_scale) if (scene_scale is not None and float(scene_scale) > 1e-6) else get_scene_scale_factor()
    fac = 1000.0 / scale
    sx = sy = sz = 0.0
    n = 0
    lo = [float("inf"), float("inf"), float("inf")]
    hi = [float("-inf"), float("-inf"), float("-inf")]
    for f in faces:
        if f is None or not getattr(f, "is_valid", True):
            continue
        c = f.calc_center_median()
        sx += float(c.x)
        sy += float(c.y)
        sz += float(c.z)
        n += 1
        for v in f.verts:
            co = v.co
            if co.x < lo[0]:
                lo[0] = float(co.x)
            if co.y < lo[1]:
                lo[1] = float(co.y)
            if co.z < lo[2]:
                lo[2] = float(co.z)
            if co.x > hi[0]:
                hi[0] = float(co.x)
            if co.y > hi[1]:
                hi[1] = float(co.y)
            if co.z > hi[2]:
                hi[2] = float(co.z)
    if n == 0:
        return None, None
    cen_mm = [round((sx / n) * fac, 2), round((sy / n) * fac, 2), round((sz / n) * fac, 2)]
    bbox_mm = [
        round(lo[0] * fac, 2), round(lo[1] * fac, 2), round(lo[2] * fac, 2),
        round(hi[0] * fac, 2), round(hi[1] * fac, 2), round(hi[2] * fac, 2),
    ]
    return cen_mm, bbox_mm


def points_world_centroid_and_bbox_mm(
    pts: Sequence[Any],
    *,
    scene_scale: float | None = None,
) -> tuple[list[float] | None, list[float] | None]:
    """Compute physical `1:1 m` mm centroid & bbox for a sequence of world-space 3D points."""
    if not pts:
        return None, None
    scale = float(scene_scale) if (scene_scale is not None and float(scene_scale) > 1e-6) else get_scene_scale_factor()
    fac = 1000.0 / scale
    sx = sy = sz = 0.0
    n = 0
    lo = [float("inf"), float("inf"), float("inf")]
    hi = [float("-inf"), float("-inf"), float("-inf")]
    for p in pts:
        x = float(p.x) if hasattr(p, "x") else float(p[0])
        y = float(p.y) if hasattr(p, "y") else float(p[1])
        z = float(p.z) if hasattr(p, "z") else float(p[2])
        sx += x
        sy += y
        sz += z
        n += 1
        if x < lo[0]:
            lo[0] = x
        if y < lo[1]:
            lo[1] = y
        if z < lo[2]:
            lo[2] = z
        if x > hi[0]:
            hi[0] = x
        if y > hi[1]:
            hi[1] = y
        if z > hi[2]:
            hi[2] = z
    if n == 0:
        return None, None
    cen_mm = [round((sx / n) * fac, 2), round((sy / n) * fac, 2), round((sz / n) * fac, 2)]
    bbox_mm = [
        round(lo[0] * fac, 2), round(lo[1] * fac, 2), round(lo[2] * fac, 2),
        round(hi[0] * fac, 2), round(hi[1] * fac, 2), round(hi[2] * fac, 2),
    ]
    return cen_mm, bbox_mm

