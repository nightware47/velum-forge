"""Velum Forge Studio — Local Desktop App Backend, Reference Manager, Optional Review Loop & Live Runner."""
from __future__ import annotations

import json
import mimetypes
import os
import platform
import queue
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import CAD_ENGINE_DIR, EXAMPLES_DIR, PLUGIN_SRC_DIR, REPO_ROOT, UI_DIR, __version__
from .bake_guard import (
    build_safe_blender_bake_cmd,
    build_safe_cycles_env,
    default_safe_threads,
    gpu_bake_lock,
    windows_creationflags,
)
from .brief import DEFAULT_NANOBANANA_IMAGE_MODEL, analyze_references_dir, build_asset_brief
from .doctor import (
    find_blender_exe,
    find_venv_python,
    get_design_output_dir,
    install_ai_integrations,
    run_doctor,
    set_custom_blender_exe,
)
from .genres.registry import canonical_kind, list_subcategories, resolve_methodology
from .generator import (
    build_agent_handoff_prompt,
    build_ai_cli_invocation,
    detect_ai_clis,
    generate_parametric_scripts,
    slugify,
)
from .glb_audit import audit_asset_glb, audit_glb_geometry
from .pbr_audit import audit_asset_pbr, discover_pbr_texture_sets
from .references import (
    analyze_reference_image,
    normalize_detail_overrides,
    normalize_detail_tier,
    save_uploaded_reference,
    sync_references_into_spec,
)
from .review import (
    build_next_iteration_prompt,
    find_latest_qa_report,
    get_active_session_status,
    get_review_config,
    load_review_history,
    record_iteration_review,
    score_qa_report,
    set_review_config,
    snapshot_iteration_renders,
    start_new_review_session,
)
from .scaffold import scaffold_asset

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_PROCS: dict[str, subprocess.Popen[str]] = {}

_EVENTS_LOCK = threading.Lock()
_SSE_CLIENTS: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
_ACTIVITY_EVENTS: list[dict[str, Any]] = []
_MAX_ACTIVITY_EVENTS = 250

_WORKSPACE_LOCK = threading.Lock()
_ACTIVE_WORKSPACE_DIR: str = ""
_CUSTOM_SCAN_ROOTS: list[Path] = []

_AUDIT_CACHE_LOCK = threading.Lock()
_GLB_AUDIT_CACHE: dict[tuple[str, float, int, str], dict[str, Any]] = {}
_PBR_AUDIT_CACHE: dict[tuple[str, str, tuple[tuple[str, float, int], ...]], dict[str, Any]] = {}

ROBLOX_STUDS_PER_METER = 4.0  # Velum Forge / Project Americas ARCH_SCALE (4.0 studs = 1.0 m)


def _broadcast_event(event_type: str, payload: dict[str, Any]) -> None:
    """Push a real-time SSE event to all connected Studio dashboard clients."""
    with _EVENTS_LOCK:
        dead: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
        for q in _SSE_CLIENTS:
            try:
                q.put_nowait((event_type, payload))
            except queue.Full:
                dead.append(q)
        for q in dead:
            if q in _SSE_CLIENTS:
                _SSE_CLIENTS.remove(q)


def _record_activity(
    kind: str,
    summary: str,
    *,
    asset_name: str = "",
    asset_dir: str = "",
    action: str = "info",
) -> dict[str, Any]:
    ev = {
        "id": uuid.uuid4().hex[:8],
        "ts": time.time(),
        "kind": kind,
        "action": action,
        "summary": summary,
        "asset_name": asset_name,
        "asset_dir": asset_dir,
    }
    with _EVENTS_LOCK:
        _ACTIVITY_EVENTS.append(ev)
        if len(_ACTIVITY_EVENTS) > _MAX_ACTIVITY_EVENTS:
            del _ACTIVITY_EVENTS[: len(_ACTIVITY_EVENTS) - _MAX_ACTIVITY_EVENTS]
    _broadcast_event("activity", ev)
    return ev


def _register_workspace_root(workspace_dir: str) -> list[str]:
    """Register an active IDE / VelumCode workspace folder for read-only asset discovery."""
    global _ACTIVE_WORKSPACE_DIR
    ws = str(workspace_dir or "").strip()
    if ws and Path(ws).is_dir():
        rp = Path(ws).resolve()
        with _WORKSPACE_LOCK:
            _ACTIVE_WORKSPACE_DIR = str(rp)
            for cand in (rp / "assets" / "models", rp / "examples", rp):
                if cand.is_dir() and cand not in _CUSTOM_SCAN_ROOTS:
                    _CUSTOM_SCAN_ROOTS.append(cand)
    return [str(r) for r in _default_scan_roots()]


def _default_scan_roots() -> list[Path]:
    roots = [EXAMPLES_DIR]
    vf_assets = REPO_ROOT / "assets" / "models"
    if vf_assets.is_dir() and vf_assets not in roots:
        roots.append(vf_assets)
    for desk in (Path.home() / "OneDrive" / "Desktop", Path.home() / "Desktop"):
        if desk.is_dir():
            try:
                for proj in desk.iterdir():
                    if proj.is_dir():
                        cand = proj / "assets" / "models"
                        if cand.is_dir() and cand not in roots:
                            roots.append(cand)
            except OSError:
                pass
    extra = os.environ.get("VELUM_ASSET_ROOTS", "")
    for item in extra.split(os.pathsep):
        if item.strip() and Path(item).is_dir():
            rp = Path(item).resolve()
            if rp not in roots:
                roots.append(rp)
    with _WORKSPACE_LOCK:
        for cr in _CUSTOM_SCAN_ROOTS:
            if cr.is_dir() and cr not in roots:
                roots.append(cr)
    return roots


def _allowed_roots() -> list[Path]:
    roots = _default_scan_roots() + [REPO_ROOT, get_design_output_dir()]
    with _WORKSPACE_LOCK:
        if _ACTIVE_WORKSPACE_DIR and Path(_ACTIVE_WORKSPACE_DIR).is_dir():
            roots.append(Path(_ACTIVE_WORKSPACE_DIR))
    for r in list(roots):
        qa_parent = r.parent.parent / ".qa-out" if r.name == "models" else r.parent / ".qa-out"
        if qa_parent.is_dir():
            roots.append(qa_parent)
    return [p.resolve() for p in roots if p.exists()]


def _cached_glb_audit(glb_path: Path | None, *, asset_spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run pure-Python `audit_glb_geometry` with mtime/size caching (zero Blender launches)."""
    if glb_path is None or not glb_path.is_file():
        return {"available": False, "passed": True, "issues": []}
    try:
        rp = glb_path.resolve()
        st = rp.stat()
        kind = str((asset_spec or {}).get("kind") or "")
        key = (str(rp), round(st.st_mtime, 3), int(st.st_size), kind)
        with _AUDIT_CACHE_LOCK:
            cached = _GLB_AUDIT_CACHE.get(key)
            if cached is not None:
                return cached
        res = audit_glb_geometry(rp, asset_spec=asset_spec, kind=kind or None, allow_arch_scale_4x=True)
        with _AUDIT_CACHE_LOCK:
            if len(_GLB_AUDIT_CACHE) > 128:
                _GLB_AUDIT_CACHE.clear()
            _GLB_AUDIT_CACHE[key] = res
        return res
    except Exception as exc:
        return {"available": False, "passed": False, "error": str(exc), "issues": []}


def _cached_pbr_audit(asset_dir: Path, *, kind: str | None = None) -> dict[str, Any]:
    """Run deterministic `audit_asset_pbr` with texture mtime/size caching."""
    try:
        rsub = asset_dir.resolve()
        maps = discover_pbr_texture_sets(rsub)
        if not maps:
            return {"available": False, "passed": True, "checked_maps": 0, "score": 10.0, "issues": [], "maps": {}}
        sig_items: list[tuple[str, float, int]] = []
        for ch in sorted(maps):
            mp = maps[ch]
            try:
                st = mp.stat()
                sig_items.append((str(mp), round(st.st_mtime, 3), int(st.st_size)))
            except OSError:
                sig_items.append((str(mp), 0.0, 0))
        key = (str(rsub), str(kind or ""), tuple(sig_items))
        with _AUDIT_CACHE_LOCK:
            cached = _PBR_AUDIT_CACHE.get(key)
            if cached is not None:
                return cached
        res = audit_asset_pbr(rsub, kind=kind)
        with _AUDIT_CACHE_LOCK:
            if len(_PBR_AUDIT_CACHE) > 128:
                _PBR_AUDIT_CACHE.clear()
            _PBR_AUDIT_CACHE[key] = res
        return res
    except Exception as exc:
        return {"available": False, "passed": True, "error": str(exc), "issues": []}


def _discover_model_exports_and_revisions(sub: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read-only scan of existing exported 3D meshes (.glb/.gltf/.obj/.fbx) and archived GLB revisions."""
    seen: set[Path] = set()
    all_exports: list[Path] = []
    scan_patterns = (
        ("export", ("*.glb", "*.gltf", "*.obj", "*.fbx")),
        ("exports", ("*.glb", "*.gltf", "*.obj", "*.fbx")),
        ("roblox", ("*.fbx", "*.glb", "*.gltf", "*.obj")),
        ("", ("*.glb", "*.gltf", "*.obj", "*.fbx")),
        ("lods", ("*.glb", "*.gltf")),
    )
    for rel_dir, globs in scan_patterns:
        base = (sub / rel_dir) if rel_dir else sub
        if not base.is_dir():
            continue
        for pat in globs:
            for fp in sorted(base.glob(pat)):
                rp = fp.resolve()
                if rp.is_file() and rp not in seen:
                    seen.add(rp)
                    all_exports.append(rp)

    viewport_models = [p for p in all_exports if p.suffix.lower() in (".glb", ".gltf", ".obj")]

    def _model_rank(p: Path) -> tuple[int, int, str]:
        low = p.stem.lower()
        name_r = 0 if "lod0" in low else (3 if any(k in low for k in ("lod1", "lod2", "lod3")) else 1)
        ext_r = 0 if p.suffix.lower() == ".glb" else (1 if p.suffix.lower() == ".gltf" else 2)
        return (name_r, ext_r, p.name.lower())

    viewport_models.sort(key=_model_rank)
    model_exports: list[dict[str, Any]] = []
    for p in viewport_models[:16]:
        try:
            st = p.stat()
            rel = p.relative_to(sub.resolve()).as_posix()
        except Exception:
            st = None
            rel = p.name
        model_exports.append(
            {
                "label": p.name,
                "rel": rel,
                "ext": p.suffix.lower().lstrip("."),
                "path": str(p),
                "mtime": round(st.st_mtime, 3) if st else 0.0,
                "size": int(st.st_size) if st else 0,
            }
        )

    revisions: list[dict[str, Any]] = []
    rev_seen: set[Path] = set()
    # Include archived iteration GLBs in reviews/iter_XX/ plus exported GLBs/LODs for read-only scrubbing
    rev_dir = sub / "reviews"
    if rev_dir.is_dir():
        for iter_d in sorted(rev_dir.glob("iter_*")):
            if not iter_d.is_dir():
                continue
            for gf in sorted(iter_d.glob("*.glb")):
                rg = gf.resolve()
                if rg.is_file() and rg not in rev_seen:
                    rev_seen.add(rg)
                    st = rg.stat()
                    revisions.append(
                        {
                            "label": f"{iter_d.name}: {gf.name}",
                            "path": str(rg),
                            "mtime": round(st.st_mtime, 3),
                            "size": int(st.st_size),
                        }
                    )
    for item in model_exports:
        if item["ext"] in ("glb", "obj"):
            rp = Path(item["path"]).resolve()
            if rp not in rev_seen:
                rev_seen.add(rp)
                revisions.append(
                    {
                        "label": item["rel"],
                        "path": item["path"],
                        "mtime": item["mtime"],
                        "size": item["size"],
                    }
                )
    return model_exports, revisions


def _is_safe_local_file(p: Path) -> bool:
    try:
        rp = p.resolve()
        if not rp.is_file():
            return False
        return any(rp == root or root in rp.parents for root in _allowed_roots())
    except Exception:
        return False


_STAGE0_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _lean_session_status(hist: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return active review session quota summary without duplicating full iteration entries."""
    full = get_active_session_status(hist, cfg)
    return {k: v for k, v in full.items() if k != "session_iterations"}


def _classify_depth_normal_image(img_path: Path) -> tuple[int, str, str]:
    """Return `(sort_rank, map_kind, display_label)` for files in `references/depth_normal/` (Normal-First)."""
    stem = img_path.stem
    low = stem.lower()
    if low.endswith("_relief_sheet"):
        base = stem[: -len("_relief_sheet")]
        return (0, "relief_sheet", f"Relief Sheet: {base}")
    if low.endswith("_normal_nb") or low.endswith("_normal_nanobanana"):
        base = stem.rsplit("_normal_", 1)[0]
        return (1, "nb3_normal", f"NB3 Normal: {base}")
    if low.endswith("_normal"):
        base = stem[: -len("_normal")]
        return (2, "normal", f"Normal: {base}")
    if low.endswith("_depth_nb") or low.endswith("_depth_nanobanana"):
        base = stem.rsplit("_depth_", 1)[0]
        return (3, "nb3_depth", f"NB3 Depth: {base}")
    if low.endswith("_depth"):
        base = stem[: -len("_depth")]
        return (4, "depth", f"Depth: {base}")
    return (5, "stage0_map", f"Stage 0 Map: {stem}")


def _collect_stage0_intel(sub: Path, qa_file: Path | None) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Collect Stage 0 NB3 normal/depth maps, per-part feature cards, audit sheets & cross-ref reconciliation."""
    ref_dir = sub / "references"
    dn_dir = ref_dir / "depth_normal"
    parts_dir = ref_dir / "parts"

    dn_entries: list[tuple[int, dict[str, str]]] = []
    if dn_dir.is_dir():
        for img in sorted(dn_dir.iterdir()):
            if img.is_file() and img.suffix.lower() in _STAGE0_IMG_EXTS:
                rank, mkind, lbl = _classify_depth_normal_image(img)
                dn_entries.append(
                    (
                        rank,
                        {
                            "label": lbl,
                            "kind": mkind,
                            "filename": img.name,
                            "path": str(img.resolve()),
                        },
                    )
                )
    dn_entries.sort(key=lambda item: (item[0], item[1]["filename"]))
    depth_normal_maps = [item[1] for item in dn_entries]

    part_cards: list[dict[str, str]] = []
    if parts_dir.is_dir():
        for img in sorted(parts_dir.rglob("*")):
            if img.is_file() and img.suffix.lower() in _STAGE0_IMG_EXTS:
                rel_parent = img.parent.name if img.parent != parts_dir else ""
                part_id = img.stem[:-5] if img.stem.endswith("_card") else img.stem
                lbl = f"Part: {part_id} ({rel_parent})" if rel_parent else f"Part: {part_id}"
                part_cards.append(
                    {
                        "label": lbl,
                        "part_id": part_id,
                        "ref_stem": rel_parent,
                        "filename": img.name,
                        "path": str(img.resolve()),
                    }
                )

    search_dirs: list[Path] = [sub / "renders", sub / "previews", sub]
    if qa_file and qa_file.is_file() and qa_file.parent not in search_dirs:
        search_dirs.append(qa_file.parent)

    audit_specs: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        ("normal_audit", "3D Normal Audit", ("qa_contact_normal_audit.png", "contact_sheet_normal_audit.png")),
        ("normal_verification", "Normal Verification", ("normal_verification.png",)),
        ("topology", "Topology & Clay Seams", ("contact_sheet_topology.png", "qa_contact_topology.png")),
        ("seam_macros", "Seam & Joint Macros", ("contact_sheet_seam_macros.png", "qa_contact_seam_macros.png")),
    )
    audit_sheets: list[dict[str, str]] = []
    extra_images: list[dict[str, str]] = []
    for key, label, filenames in audit_specs:
        found_path: Path | None = None
        for d in search_dirs:
            if not d.is_dir():
                continue
            for fname in filenames:
                cand = d / fname
                if cand.is_file():
                    found_path = cand.resolve()
                    break
            if found_path is not None:
                break
        if found_path is not None:
            p_str = str(found_path)
            audit_sheets.append({"key": key, "label": label, "filename": found_path.name, "path": p_str})
            extra_images.append({"label": label, "path": p_str})

    brief_file = sub / "asset_brief.json"
    ref_analysis_file = ref_dir / "ref_analysis.json"
    brief_data: dict[str, Any] = {}
    if brief_file.is_file():
        try:
            brief_data = json.loads(brief_file.read_text(encoding="utf-8-sig"))
        except Exception:
            brief_data = {}
    ref_an_data: dict[str, Any] = {}
    if isinstance(brief_data.get("reference_analysis"), dict) and brief_data["reference_analysis"]:
        ref_an_data = brief_data["reference_analysis"]
    elif ref_analysis_file.is_file():
        try:
            ref_an_data = json.loads(ref_analysis_file.read_text(encoding="utf-8-sig"))
        except Exception:
            ref_an_data = {}

    raw_recon = ref_an_data.get("cross_ref_reconciliation") if isinstance(ref_an_data, dict) else None
    cross_ref_recon: dict[str, Any] | None = None
    if isinstance(raw_recon, dict):
        vmat_raw = raw_recon.get("variant_option_matrix") if isinstance(raw_recon.get("variant_option_matrix"), dict) else {}
        vslots_lean: dict[str, Any] = {}
        for pid, vinfo in (vmat_raw.get("varying_slots") or {}).items():
            if isinstance(vinfo, dict):
                vslots_lean[str(pid)] = {
                    "status": vinfo.get("status"),
                    "present_in": list(vinfo.get("present_in") or []),
                    "absent_in": list(vinfo.get("absent_in") or []),
                    "aspect_spread_frac": vinfo.get("aspect_spread_frac"),
                    "forms_observed": list(vinfo.get("forms_observed") or []),
                    "recommendation": vinfo.get("recommendation"),
                }
        cross_ref_recon = {
            "count": int(raw_recon.get("count") or 0),
            "canonical_refs": list(raw_recon.get("canonical_refs") or []),
            "variant_refs": list(raw_recon.get("variant_refs") or []),
            "detected_differences": list(raw_recon.get("detected_differences") or [])[:24],
            "per_ref_roles": dict(raw_recon.get("per_ref_roles") or {}),
            "variant_option_matrix": {
                "clean_profile_refs_analyzed": int(vmat_raw.get("clean_profile_refs_analyzed") or 0),
                "invariant_core_zones": list(vmat_raw.get("invariant_core_zones") or []),
                "varying_slots": vslots_lean,
            },
        }

    normal_sources: list[str] = []
    depth_sources: list[str] = []
    for item in (ref_an_data.get("references") or []) if isinstance(ref_an_data, dict) else []:
        if not isinstance(item, dict):
            continue
        ns = str(item.get("normal_source") or "").strip()
        ds = str(item.get("depth_source") or "").strip()
        if ns and ns not in normal_sources:
            normal_sources.append(ns)
        if ds and ds not in depth_sources:
            depth_sources.append(ds)

    nb_meta = ref_an_data.get("nanobanana") if isinstance(ref_an_data, dict) else None
    nb_summary: dict[str, Any] | None = None
    if isinstance(nb_meta, dict):
        nb_summary = {
            "enabled": bool(nb_meta.get("enabled", False)),
            "available": bool(nb_meta.get("available", False)),
            "image_model": nb_meta.get("image_model"),
            "reason": nb_meta.get("reason"),
            "synthesized_turnaround_path": nb_meta.get("synthesized_turnaround_path"),
        }

    stage0 = {
        "has_brief": brief_file.is_file(),
        "has_proportion_sheet": (sub / "PROPORTION_SHEET.md").is_file(),
        "has_ref_analysis": ref_analysis_file.is_file() or bool(ref_an_data),
        "depth_normal_maps": depth_normal_maps,
        "part_cards": part_cards,
        "audit_sheets": audit_sheets,
        "normal_sources": normal_sources,
        "depth_sources": depth_sources,
        "nanobanana": nb_summary,
        "cross_ref_reconciliation": cross_ref_recon,
    }
    return stage0, extra_images


def discover_assets() -> list[dict[str, Any]]:
    """Scan configured asset roots and assemble metadata, references, renders, QA, reviews, PBR & LODs."""
    assets: list[dict[str, Any]] = []
    seen_dirs: set[Path] = set()

    for root in _default_scan_roots():
        if not root.is_dir():
            continue
        source_label = (
            "Velum Forge Workspace"
            if root == EXAMPLES_DIR
            else root.parent.parent.name
            if root.name == "models"
            else root.name
        )
        for sub in sorted(root.iterdir()):
            if not sub.is_dir() or sub.name.startswith((".", "_")):
                continue
            rsub = sub.resolve()
            if rsub in seen_dirs:
                continue
            seen_dirs.add(rsub)

            py_files = sorted(sub.glob("*.py"))
            blends = sorted(sub.glob("*.blend"))
            spec_file = sub / "asset_spec.json"
            if not py_files and not blends and not spec_file.is_file():
                continue

            build_script = next(
                (p for p in py_files if p.name.startswith("build_") and "hardware" not in p.name),
                py_files[0] if py_files else None,
            )
            bake_script = next((p for p in py_files if "bake" in p.name), None)
            main_blend = next((p for p in blends if "variants_lods" in p.name), blends[0] if blends else None)

            spec_data: dict[str, Any] = {}
            if spec_file.is_file():
                try:
                    spec_data = json.loads(spec_file.read_text(encoding="utf-8-sig"))
                except Exception:
                    pass

            report_data: dict[str, Any] = {}
            rep_file = sub / "variants_and_lods_report.json"
            if rep_file.is_file():
                try:
                    report_data = json.loads(rep_file.read_text(encoding="utf-8-sig"))
                except Exception:
                    pass

            qa_file = find_latest_qa_report(rsub)
            qa_raw: dict[str, Any] | None = None
            if qa_file and qa_file.is_file():
                try:
                    qa_raw = json.loads(qa_file.read_text(encoding="utf-8-sig"))
                except Exception:
                    qa_raw = None
            review_cfg = get_review_config(rsub)
            qa_summary = score_qa_report(qa_raw, review_cfg)
            review_history = load_review_history(rsub)
            session_status = _lean_session_status(review_history, review_cfg)
            review_history["session_status"] = session_status
            stage0_info, stage0_audit_imgs = _collect_stage0_intel(rsub, qa_file)

            # Collect reference images (with perspective vs ortho metadata)
            spec_ref_by_name = {
                str(r.get("filename") or Path(r.get("path", "")).name).lower(): r
                for r in (spec_data.get("references") or [])
            }
            ref_images: list[dict[str, Any]] = []
            ref_dir = sub / "references"
            if ref_dir.is_dir():
                for rf in sorted(ref_dir.iterdir()):
                    if rf.is_file() and rf.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                        meta = spec_ref_by_name.get(rf.name.lower(), {})
                        proj = meta.get("projection", "perspective")
                        vw = meta.get("view", "hero")
                        tag = "ORTHO" if proj == "ortho_blueprint" else "PERSP"
                        ref_images.append(
                            {
                                "label": f"Ref [{tag}]: {rf.stem}",
                                "path": str(rf.resolve()),
                                "view": vw,
                                "projection": proj,
                                "camera": meta.get("camera") or {},
                            }
                        )

            # Collect renders, QA sheets, progression sheet & previews
            images: list[dict[str, str]] = []
            seen_imgs: set[Path] = set()

            prog_sheet = sub / "reviews" / "iteration_progression.png"
            if prog_sheet.is_file():
                rp = prog_sheet.resolve()
                seen_imgs.add(rp)
                images.append({"label": "Iteration Progression", "path": str(rp)})

            for img_dir_name in ("renders", "previews"):
                idir = sub / img_dir_name
                if idir.is_dir():
                    for im in sorted(idir.glob("*.png")):
                        rim = im.resolve()
                        if rim not in seen_imgs:
                            seen_imgs.add(rim)
                            if im.stem == "ref_comparison":
                                lbl = "Ref vs Model"
                            elif im.stem == "iteration_progression":
                                continue
                            elif im.stem in ("qa_contact_normal_audit", "contact_sheet_normal_audit"):
                                lbl = "3D Normal Audit"
                            elif im.stem == "normal_verification":
                                lbl = "Normal Verification"
                            elif im.stem in ("qa_contact_topology", "contact_sheet_topology"):
                                lbl = "Topology & Clay Seams"
                            elif im.stem in ("qa_contact_seam_macros", "contact_sheet_seam_macros"):
                                lbl = "Seam & Joint Macros"
                            elif im.stem.startswith("refcam_"):
                                lbl = "Matched " + im.stem.replace("_", " ").title()
                            else:
                                lbl = im.stem.replace("_", " ").title()
                            images.append({"label": lbl, "path": str(rim)})
            for aud_im in stage0_audit_imgs:
                ap = Path(aud_im["path"]).resolve()
                if ap not in seen_imgs:
                    seen_imgs.add(ap)
                    images.append(aud_im)
            if not images and (sub / "preview.png").is_file():
                images.append({"label": "Preview", "path": str((sub / "preview.png").resolve())})

            def _img_rank(item: dict[str, str]) -> tuple[int, str]:
                lo_l = item["label"].lower()
                if "iteration progression" in lo_l:
                    return (0, item["label"])
                if "ref vs model" in lo_l:
                    return (1, item["label"])
                if any(k in lo_l for k in ("3d normal audit", "normal verification", "topology", "seam & joint macros")):
                    return (2, item["label"])
                if "streetview" in lo_l:
                    return (3, item["label"])
                if "lineup" in lo_l or "macro" in lo_l:
                    return (4, item["label"])
                if "matched refcam" in lo_l:
                    return (5, item["label"])
                return (6, item["label"])

            images.sort(key=_img_rank)

            pbr_maps: list[dict[str, str]] = []
            tex_root = sub / "textures"
            if tex_root.is_dir():
                sub_tex = sorted([d for d in tex_root.iterdir() if d.is_dir()])
                scan_t = sub_tex[0] if sub_tex else tex_root
                meta_by_name: dict[str, tuple[str, str, str]] = {}
                if report_data:
                    for vname, vinfo in (report_data.get("variants") or {}).items():
                        tex_tree = (vinfo or {}).get("textures") or {}
                        for skey, val in tex_tree.items():
                            if isinstance(val, dict):
                                for mk, mp_str in val.items():
                                    meta_by_name[Path(mp_str).name] = (vname, skey, mk)
                            elif isinstance(val, str):
                                meta_by_name[Path(val).name] = (vname, "", skey)
                known_maps = ("Color", "Normal", "Roughness", "Metalness", "AO", "ORM")
                primary_variant = next(iter((report_data or {}).get("variants") or {}), "")
                raw_maps: list[dict[str, str]] = []
                counts: dict[str, int] = {}
                for mp in sorted(scan_t.glob("*.png")):
                    vname = ""
                    if mp.name in meta_by_name:
                        vname, skey, mk = meta_by_name[mp.name]
                        base_lbl = f"{skey} · {mk}" if skey else mk
                    else:
                        parts = mp.stem.split("_")
                        mk = parts[-1]
                        skey = parts[-2] if (len(parts) >= 3 and parts[-1] in known_maps) else ""
                        base_lbl = f"{skey} · {mk}" if skey else mk
                    counts[base_lbl] = counts.get(base_lbl, 0) + 1
                    raw_maps.append({"base": base_lbl, "vname": vname, "set": skey, "map": mk, "path": str(mp.resolve())})
                for item in raw_maps:
                    lbl = item["base"]
                    if counts.get(lbl, 0) > 1 and item["vname"] and item["vname"] != primary_variant:
                        lbl = f"{lbl} ({item['vname']})"
                    elif counts.get(lbl, 0) > 1 and not item["vname"]:
                        lbl = f"{lbl} ({Path(item['path']).stem})"
                    pbr_maps.append({"label": lbl, "set": item["set"], "map": item["map"], "path": item["path"]})

            hero_img = next(
                (
                    i["path"]
                    for i in images
                    if any(k in i["label"].lower() for k in ("iteration progression", "ref vs model", "streetview", "lineup"))
                ),
                images[0]["path"] if images else (ref_images[0]["path"] if ref_images else None),
            )

            inferred_kind = spec_data.get("kind") or (
                "building"
                if any(k in sub.name for k in ("cafe", "building", "hotel", "restaurant", "street"))
                else "weapon"
                if any(k in sub.name for k in ("smg", "rifle", "pistol", "shotgun", "carbine", "weapon"))
                else "prop"
            )
            c_kind = canonical_kind(inferred_kind)
            meth = resolve_methodology(inferred_kind, subcategory=spec_data.get("subcategory") or spec_data.get("ugc_type"), prompt=spec_data.get("prompt") or sub.name)
            hp_on = bool(spec_data.get("high_poly_uncapped", False))
            raw_mt = spec_data.get("qa_max_tris")
            if raw_mt is not None:
                qa_max_tris = int(raw_mt)
            elif hp_on:
                qa_max_tris = 0
            elif c_kind == "ugc":
                qa_max_tris = 4000
            else:
                qa_max_tris = 300000
            if spec_data.get("qa_profile"):
                qa_profile = spec_data["qa_profile"]
            elif c_kind == "ugc":
                qa_profile = "roblox-ugc"
            elif hp_on or inferred_kind in ("building", "arch") or len(pbr_maps) > 12:
                qa_profile = "game"
            else:
                qa_profile = "roblox"
            detail_tier = normalize_detail_tier(
                spec_data.get("detail_tier"),
                high_poly=hp_on if "detail_tier" not in spec_data else False,
            )
            detail_overrides = normalize_detail_overrides(spec_data.get("detail_overrides"))

            model_exports, model_revisions = _discover_model_exports_and_revisions(rsub)
            primary_model_export = model_exports[0]["path"] if model_exports else None
            primary_glb_path = next(
                (Path(m["path"]) for m in model_exports if m.get("ext") == "glb"),
                None,
            )
            glb_audit = _cached_glb_audit(primary_glb_path, asset_spec=spec_data or None)
            pbr_audit = _cached_pbr_audit(rsub, kind=inferred_kind)

            assets.append(
                {
                    "id": f"{source_label}:{sub.name}",
                    "name": sub.name,
                    "title": spec_data.get("title") or sub.name.replace("_", " ").title(),
                    "kind": inferred_kind,
                    "subcategory": spec_data.get("subcategory") or meth.subcategory,
                    "ugc_type": spec_data.get("ugc_type") or (meth.subcategory if c_kind == "ugc" else None),
                    "qa_profile": qa_profile,
                    "high_poly_uncapped": hp_on,
                    "qa_max_tris": qa_max_tris,
                    "include_botanics": bool(spec_data.get("include_botanics", False)),
                    "include_roads": bool(spec_data.get("include_roads", False)),
                    "generate_lods": bool(spec_data.get("generate_lods", False)),
                    "generate_variants": bool(spec_data.get("generate_variants", False)),
                    "detail_tier": detail_tier,
                    "detail_overrides": detail_overrides,
                    "allow_web_research": bool(spec_data.get("allow_web_research", False) or spec_data.get("reference_urls")),
                    "reference_urls": list(spec_data.get("reference_urls") or []),
                    "bake_res": int(spec_data.get("bake_res") or 2048),
                    "prompt": spec_data.get("prompt") or "",
                    "ortho_blueprint_grid": bool(spec_data.get("ortho_blueprint_grid", False)),
                    "extracted_palette": spec_data.get("extracted_palette") or [],
                    "source": source_label,
                    "dir": str(rsub),
                    "build_script": str(build_script.resolve()) if build_script else None,
                    "bake_script": str(bake_script.resolve()) if bake_script else None,
                    "blend_file": str(main_blend.resolve()) if main_blend else None,
                    "model_exports": model_exports,
                    "primary_model_export": primary_model_export,
                    "model_revisions": model_revisions,
                    "glb_audit": glb_audit,
                    "pbr_audit": pbr_audit,
                    "has_variants_report": bool(report_data),
                    "report": report_data,
                    "qa_summary": qa_summary,
                    "review_loop": review_cfg,
                    "review_history": review_history,
                    "session_status": session_status,
                    "stage0": stage0_info,
                    "cross_ref_reconciliation": stage0_info.get("cross_ref_reconciliation"),
                    "hero_image": hero_img,
                    "images": images,
                    "references": ref_images,
                    "pbr_maps": pbr_maps,
                    "handoff_prompt": build_agent_handoff_prompt(rsub),
                    "next_iteration_prompt": build_next_iteration_prompt(rsub),
                }
            )
    return assets


def stage_roblox_asset_handoff(
    asset_dir: Path,
    workspace_dir: Path | None = None,
) -> dict[str, Any]:
    """Package exported 3D meshes (`roblox/`, `export/`, `exports/`), `.studio_setup.luau` & PBR textures for Roblox Studio.

    Uses Velum Forge's canonical `4.0` studs/m (`ROBLOX_STUDS_PER_METER = 4.0`, matching `ARCH_SCALE` and
    Project Americas) and preserves Roblox-specific flat non-zero `MetalnessMap`/`RoughnessMap` swatches.
    """
    rsub = asset_dir.resolve()
    if not rsub.is_dir():
        return {"ok": False, "error": f"Asset directory not found: {rsub}"}

    def _load_json_dict(p: Path) -> dict[str, Any]:
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig", errors="replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    spec_data = _load_json_dict(rsub / "asset_spec.json")
    qa_file = find_latest_qa_report(rsub)
    qa_data = _load_json_dict(qa_file) if qa_file else _load_json_dict(rsub / "qa_report.json")
    slug = str(spec_data.get("slug") or rsub.name)
    title = str(spec_data.get("title") or slug.replace("_", " ").title())

    # Discover candidate 3D meshes across roblox/, export/, exports/, baked/, and asset root
    ext_rank = {".fbx": 0, ".glb": 1, ".gltf": 2, ".obj": 3}
    search_mesh_dirs = [
        (0, rsub / "roblox"),
        (1, rsub / "export"),
        (2, rsub / "exports"),
        (3, rsub / "baked"),
        (4, rsub),
    ]
    mesh_ranked: list[tuple[int, int, int, str, Path]] = []
    seen_meshes: set[Path] = set()
    for dir_rank, sdir in search_mesh_dirs:
        if not sdir.is_dir():
            continue
        iterator = sdir.glob("*") if sdir == rsub else sdir.rglob("*")
        for fp in sorted(iterator):
            if not fp.is_file() or fp.suffix.lower() not in ext_rank:
                continue
            if "roblox_handoff" in fp.parts:
                continue
            rp = fp.resolve()
            if rp in seen_meshes or rp.stat().st_size == 0:
                continue
            seen_meshes.add(rp)
            low = fp.stem.lower()
            lod_rank = 0 if "lod0" in low else (2 if any(k in low for k in ("lod1", "lod2", "lod3")) else 1)
            mesh_ranked.append((dir_rank, ext_rank[fp.suffix.lower()], lod_rank, fp.name.lower(), rp))
    mesh_ranked.sort(key=lambda t: (t[0], t[1], t[2], t[3]))
    mesh_candidates = [t[4] for t in mesh_ranked]

    if not mesh_candidates:
        return {
            "ok": False,
            "error": (
                f"No non-empty exported 3D mesh (.fbx/.glb/.gltf/.obj) found in {rsub} "
                "(checked roblox/, export/, exports/, baked/, and asset root). "
                "Run Bake & Export first so Roblox Studio has a mesh to import."
            ),
        }

    # Discover generated `.studio_setup.luau` / setup Luau scripts
    luau_found: list[Path] = []
    seen_luau: set[Path] = set()
    for _, sdir in search_mesh_dirs:
        if not sdir.is_dir():
            continue
        iterator = sdir.glob("*.luau") if sdir == rsub else sdir.rglob("*.luau")
        for fp in sorted(iterator):
            if not fp.is_file() or "roblox_handoff" in fp.parts:
                continue
            rp = fp.resolve()
            if rp not in seen_luau and rp.stat().st_size > 0:
                seen_luau.add(rp)
                luau_found.append(rp)
    luau_found.sort(key=lambda p: (0 if "studio_setup" in p.name.lower() else 1, p.name.lower()))

    # Discover PBR textures (prioritizing roblox/textures/ to preserve flat non-zero Roblox maps!)
    pbr_tokens = (
        "albedo",
        "basecolor",
        "base_color",
        "diffuse",
        "color",
        "normal",
        "roughness",
        "metallic",
        "metalness",
        "ao",
        "occlusion",
        "orm",
        "emissive",
        "height",
    )
    skip_dirs = {"roblox_handoff", "references", "reviews", "renders", "previews", ".qa-out", "ref_masks"}
    textures_found: list[Path] = []
    seen_tex: set[Path] = set()
    for tdir in (rsub / "roblox" / "textures", rsub / "textures", rsub / "export" / "textures", rsub / "exports" / "textures", rsub / "baked", rsub / "roblox"):
        if not tdir.is_dir():
            continue
        for fp in sorted(tdir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            if any(part in skip_dirs for part in fp.parts):
                continue
            low = fp.stem.lower()
            if any(tok in low for tok in ("qa_", "contact", "ref_comparison", "_nb", "_relief_sheet")):
                continue
            if any(tok in low for tok in pbr_tokens):
                rp = fp.resolve()
                if rp not in seen_tex and rp.stat().st_size > 0:
                    seen_tex.add(rp)
                    textures_found.append(rp)

    # Compute normalized 1:1m dimensions and Roblox stud dimensions (4.0 studs/m ARCH_SCALE)
    dims_m: list[float] | None = None
    for src_dict in (qa_data, spec_data):
        for key in ("dimensions_m", "dimensions", "bbox_size"):
            raw_d = src_dict.get(key)
            if isinstance(raw_d, (list, tuple)) and len(raw_d) == 3:
                try:
                    dims_m = [round(max(0.005, float(v)), 4) for v in raw_d]
                    break
                except (TypeError, ValueError):
                    pass
            elif isinstance(raw_d, dict) and raw_d:
                vals = [float(v) for v in raw_d.values() if isinstance(v, (int, float)) and float(v) > 0]
                if len(vals) >= 3:
                    dims_m = [round(v, 4) for v in vals[:3]]
                    break
        if dims_m is not None:
            break
    if dims_m is None:
        glb_cand = next((m for m in mesh_candidates if m.suffix.lower() == ".glb"), None)
        if glb_cand is not None:
            ga = audit_glb_geometry(glb_cand, asset_spec=spec_data or None, kind=str(spec_data.get("kind") or "") or None)
            if ga.get("available") and isinstance(ga.get("bbox_normalized_m"), list) and len(ga["bbox_normalized_m"]) == 3:
                dims_m = [round(max(0.005, float(v)), 4) for v in ga["bbox_normalized_m"]]
    if dims_m is None and spec_data.get("length_m"):
        try:
            lm = max(0.05, float(spec_data["length_m"]))
            dims_m = [round(lm, 4), round(lm * 0.45, 4), round(lm * 0.35, 4)]
        except (TypeError, ValueError):
            dims_m = None
    dims_studs = [round(v * ROBLOX_STUDS_PER_METER, 2) for v in dims_m] if dims_m else None

    safe_slug = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in slug).strip("_") or "forge_asset"
    if workspace_dir and workspace_dir.is_dir():
        staged_dir = (workspace_dir / "assets" / "roblox" / safe_slug).resolve()
    else:
        staged_dir = (rsub / "roblox_handoff").resolve()
    staged_dir.mkdir(parents=True, exist_ok=True)

    staged_meshes: list[str] = []
    for mp in mesh_candidates[:8]:
        dst = staged_dir / mp.name
        if mp.resolve() != dst.resolve():
            shutil.copy2(mp, dst)
        staged_meshes.append(str(dst))

    staged_luau: list[str] = []
    for lp in luau_found[:8]:
        dst = staged_dir / lp.name
        if lp.resolve() != dst.resolve():
            shutil.copy2(lp, dst)
        staged_luau.append(str(dst))

    staged_textures: list[str] = []
    tex_out = staged_dir / "textures"
    if textures_found:
        tex_out.mkdir(parents=True, exist_ok=True)
    for tp in textures_found[:48]:
        dst = tex_out / tp.name
        if tp.resolve() != dst.resolve():
            shutil.copy2(tp, dst)
        staged_textures.append(str(dst))

    manifest = {
        "asset_name": safe_slug,
        "title": title,
        "source_dir": str(rsub),
        "staged_dir": str(staged_dir),
        "primary_mesh": staged_meshes[0],
        "meshes": staged_meshes,
        "studio_setup_luau": staged_luau[0] if staged_luau else None,
        "luau_scripts": staged_luau,
        "textures": staged_textures,
        "studs_per_meter": ROBLOX_STUDS_PER_METER,
        "dimensions_m": dims_m,
        "dimensions_studs": dims_studs,
        "recommended_import": (
            "Roblox Studio -> Avatar/Home -> Import 3D (select primary_mesh), "
            "then run studio_setup_luau in Command Bar to wire SurfaceAppearance, hinges & bay doors"
        ),
        "staged_at": time.time(),
    }
    manifest_path = staged_dir / "roblox_import_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    _record_activity(
        "export",
        f"Staged '{title}' for Roblox Studio ({len(staged_meshes)} mesh, {len(staged_luau)} Luau, {len(staged_textures)} PBR tex)",
        asset_name=safe_slug,
        asset_dir=str(rsub),
        action="roblox_handoff",
    )
    _broadcast_event("roblox_handoff", manifest)
    return {"ok": True, **manifest, "manifest_path": str(manifest_path)}


def _serialize_job(job: dict[str, Any], *, include_logs: bool = True) -> dict[str, Any]:
    out = dict(job)
    started = float(out.get("started_at") or time.time())
    finished = out.get("finished_at")
    out["elapsed_s"] = round((float(finished) if finished else time.time()) - started, 1)
    if not include_logs:
        logs = str(out.get("logs") or "")
        out["log_tail"] = "\n".join(logs.splitlines()[-12:])
        out["log_lines"] = logs.count("\n")
        out.pop("logs", None)
    return out


def _start_chained_job(
    title: str,
    steps: list[tuple[str, list[str], str]],
    *,
    use_gpu_lock: bool = False,
    env_override: dict[str, str] | None = None,
    asset_dir: str = "",
    asset_name: str = "",
) -> str:
    """Run one or more sequential pipeline commands in a background thread with SSE streaming & cancellation."""
    jid = uuid.uuid4().hex[:10]
    now = time.time()
    step_objs = [
        {"index": i, "name": sname, "status": "pending", "started_at": None, "finished_at": None, "exit_code": None}
        for i, (sname, _cmd, _cwd) in enumerate(steps)
    ]
    job: dict[str, Any] = {
        "id": jid,
        "title": title,
        "status": "running",
        "started_at": now,
        "finished_at": None,
        "exit_code": None,
        "asset_dir": asset_dir,
        "asset_name": asset_name,
        "current_step_index": 0,
        "steps": step_objs,
        "pid": None,
        "cancel_requested": False,
        "logs": f"[Velum Forge] Starting pipeline: {title}\n",
    }
    with _JOBS_LOCK:
        _JOBS[jid] = job

    _record_activity("job", f"Started job: {title}", asset_name=asset_name, asset_dir=asset_dir, action="started")
    _broadcast_event("job_update", _serialize_job(job, include_logs=False))

    def _log_line(msg: str) -> None:
        with _JOBS_LOCK:
            _JOBS[jid]["logs"] += msg + "\n"
        _broadcast_event("job_log", {"id": jid, "chunk": msg + "\n"})

    def _worker() -> None:
        rc = 0
        try:
            with gpu_bake_lock(enabled=use_gpu_lock, label=title, log_fn=_log_line):
                for idx, (step_name, cmd, cwd) in enumerate(steps):
                    with _JOBS_LOCK:
                        if _JOBS[jid]["cancel_requested"]:
                            _JOBS[jid]["status"] = "cancelled"
                            _JOBS[jid]["finished_at"] = time.time()
                            _JOBS[jid]["exit_code"] = -2
                            _JOBS[jid]["logs"] += "\n[Velum Forge] Job cancelled by user.\n"
                            snap = _serialize_job(_JOBS[jid], include_logs=False)
                            _broadcast_event("job_update", snap)
                            return
                        _JOBS[jid]["current_step_index"] = idx
                        _JOBS[jid]["steps"][idx]["status"] = "running"
                        _JOBS[jid]["steps"][idx]["started_at"] = time.time()
                        banner = f"\n--- Step {idx + 1}/{len(steps)}: {step_name} ---\n$ {' '.join(cmd)}\n\n"
                        _JOBS[jid]["logs"] += banner
                        snap = _serialize_job(_JOBS[jid], include_logs=False)
                    _broadcast_event("job_update", snap)
                    _broadcast_event("job_log", {"id": jid, "chunk": banner})

                    proc = subprocess.Popen(
                        cmd,
                        cwd=cwd,
                        env=env_override,
                        creationflags=windows_creationflags(),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    with _JOBS_LOCK:
                        _JOB_PROCS[jid] = proc
                        _JOBS[jid]["pid"] = proc.pid

                    assert proc.stdout is not None
                    for line in proc.stdout:
                        with _JOBS_LOCK:
                            _JOBS[jid]["logs"] += line
                        _broadcast_event("job_log", {"id": jid, "chunk": line})
                    rc = proc.wait()
                    with _JOBS_LOCK:
                        _JOB_PROCS.pop(jid, None)
                        _JOBS[jid]["pid"] = None
                        _JOBS[jid]["steps"][idx]["finished_at"] = time.time()
                        _JOBS[jid]["steps"][idx]["exit_code"] = rc
                        if _JOBS[jid]["cancel_requested"]:
                            _JOBS[jid]["steps"][idx]["status"] = "cancelled"
                            _JOBS[jid]["status"] = "cancelled"
                            _JOBS[jid]["finished_at"] = time.time()
                            _JOBS[jid]["exit_code"] = -2
                            _JOBS[jid]["logs"] += f"\n[Velum Forge] Step '{step_name}' cancelled.\n"
                            snap = _serialize_job(_JOBS[jid], include_logs=False)
                            _broadcast_event("job_update", snap)
                            _record_activity("job", f"Cancelled job: {title}", asset_name=asset_name, asset_dir=asset_dir, action="cancelled")
                            return
                        if rc != 0:
                            _JOBS[jid]["steps"][idx]["status"] = "failed"
                            _JOBS[jid]["exit_code"] = rc
                            _JOBS[jid]["status"] = "failed"
                            _JOBS[jid]["finished_at"] = time.time()
                            _JOBS[jid]["logs"] += f"\n[Velum Forge] Step '{step_name}' exited with code {rc}.\n"
                            snap = _serialize_job(_JOBS[jid], include_logs=False)
                            _broadcast_event("job_update", snap)
                            _record_activity("job", f"Job failed ({rc}): {title}", asset_name=asset_name, asset_dir=asset_dir, action="failed")
                            return
                        _JOBS[jid]["steps"][idx]["status"] = "done"

            with _JOBS_LOCK:
                _JOBS[jid]["exit_code"] = 0
                _JOBS[jid]["status"] = "done"
                _JOBS[jid]["finished_at"] = time.time()
                _JOBS[jid]["logs"] += f"\n[Velum Forge] All {len(steps)} step(s) completed successfully!\n"
                snap = _serialize_job(_JOBS[jid], include_logs=False)
            _broadcast_event("job_update", snap)
            _broadcast_event("assets_changed", {"ts": time.time(), "asset_dir": asset_dir})
            _record_activity("job", f"Completed job: {title}", asset_name=asset_name, asset_dir=asset_dir, action="done")
        except Exception as exc:
            with _JOBS_LOCK:
                _JOB_PROCS.pop(jid, None)
                _JOBS[jid]["pid"] = None
                _JOBS[jid]["exit_code"] = -1
                _JOBS[jid]["status"] = "failed"
                _JOBS[jid]["finished_at"] = time.time()
                _JOBS[jid]["logs"] += f"\n[Velum Forge ERROR] {exc}\n"
                snap = _serialize_job(_JOBS[jid], include_logs=False)
            _broadcast_event("job_update", snap)
            _record_activity("job", f"Job error: {title} — {exc}", asset_name=asset_name, asset_dir=asset_dir, action="failed")

    threading.Thread(target=_worker, daemon=True).start()
    return jid


def _cancel_job(jid: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        job = _JOBS.get(jid)
        if not job:
            return {"ok": False, "error": "Job not found"}
        if job.get("status") != "running":
            return {"ok": True, "status": job.get("status"), "already_finished": True}
        job["cancel_requested"] = True
        proc = _JOB_PROCS.get(jid)

    if proc is not None and proc.poll() is None:
        try:
            if platform.system() == "Windows":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5.0,
                    creationflags=windows_creationflags(),
                    check=False,
                )
            else:
                proc.terminate()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    return {"ok": True, "id": jid, "status": "cancelling"}


def _collect_git_status() -> dict[str, Any]:
    """Read local git branch/HEAD/dirty status (read-only, zero background network calls)."""
    info: dict[str, Any] = {
        "repo_dir": str(REPO_ROOT),
        "is_git": (REPO_ROOT / ".git").exists(),
        "branch": "",
        "local_sha": "",
        "local_short": "",
        "local_subject": "",
        "dirty": False,
        "version": __version__,
    }
    if not info["is_git"]:
        return info
    try:
        def _git(*args: str) -> str:
            cp = subprocess.run(
                ["git", "-C", str(REPO_ROOT), *args],
                capture_output=True,
                text=True,
                timeout=5.0,
                creationflags=windows_creationflags(),
                check=False,
            )
            return (cp.stdout or "").strip() if cp.returncode == 0 else ""

        info["branch"] = _git("rev-parse", "--abbrev-ref", "HEAD")
        full_sha = _git("rev-parse", "HEAD")
        info["local_sha"] = full_sha
        info["local_short"] = full_sha[:7]
        info["local_subject"] = _git("log", "-1", "--pretty=%s")
        info["dirty"] = bool(_git("status", "--porcelain"))
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _pull_git_clean_main() -> dict[str, Any]:
    """Manual-only fast-forward pull from `origin main`, strictly refused unless on clean `main`."""
    st = _collect_git_status()
    if not st.get("is_git"):
        return {"ok": False, "error": "Velum Forge directory is not a git checkout."}
    if st.get("branch") != "main":
        return {
            "ok": False,
            "error": f"Manual pull refused: checkout is on branch '{st.get('branch')}' (must be clean 'main').",
            "git": st,
        }
    if st.get("dirty"):
        return {
            "ok": False,
            "error": "Manual pull refused: working tree has uncommitted changes.",
            "git": st,
        }
    cp = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "pull", "--ff-only", "origin", "main"],
        capture_output=True,
        text=True,
        timeout=25.0,
        creationflags=windows_creationflags(),
        check=False,
    )
    if cp.returncode != 0:
        return {"ok": False, "error": (cp.stderr or cp.stdout or "git pull --ff-only failed").strip(), "git": _collect_git_status()}
    updated = _collect_git_status()
    _record_activity("git", f"Pulled latest origin/main (@{updated.get('local_short')})", action="updated")
    return {"ok": True, "output": (cp.stdout or "Already up to date.").strip(), "git": updated}


def _read_sibling_spec(asset_path: str) -> dict[str, Any]:
    if not asset_path:
        return {}
    p = Path(asset_path).resolve()
    spec_file = (p / "asset_spec.json") if p.is_dir() else (p.parent / "asset_spec.json")
    if spec_file.is_file():
        try:
            return json.loads(spec_file.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}
    return {}


def _bake_step_label(gen_variants: bool, gen_lods: bool) -> str:
    parts = ["2K Cycles PBR Bake"]
    if gen_variants:
        parts.append("Variants")
    if gen_lods:
        parts.append("LOD0-LOD3")
    if len(parts) == 1:
        return "2K Cycles PBR Bake (Primary Finish, Safe GPU-Only)"
    return " + ".join(parts) + " (Safe GPU-Only)"


def _build_qa_cmd(
    asset_path: str,
    profile: str = "roblox",
    fwd: str = "+Y",
    *,
    fast: bool = False,
    ortho_grid: bool = False,
    snapshot_iteration: bool = False,
    max_tris: int = 300000,
    high_poly: bool = False,
    detail_tier: str | None = None,
) -> list[str]:
    resolved_tier = normalize_detail_tier(detail_tier, high_poly=high_poly) if detail_tier is not None else None
    if platform.system() == "Windows":
        ps_exe = shutil.which("powershell") or "powershell.exe"
        cmd = [
            ps_exe,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(CAD_ENGINE_DIR / "run_qa.ps1"),
            "-Asset",
            asset_path,
            "-Profile",
            profile,
            "-MaxTris",
            str(max_tris),
            "-ForwardAxis",
            fwd,
        ]
        if resolved_tier:
            cmd.extend(["-DetailTier", resolved_tier])
        if high_poly:
            cmd.append("-HighPoly")
        if fast:
            cmd.append("-Fast")
        if ortho_grid:
            cmd.append("-OrthoGrid")
        if snapshot_iteration:
            cmd.append("-SnapshotIteration")
        return cmd

    py = find_venv_python()
    cmd = [py, "-m", "velum_forge.cli", "qa", asset_path, "--profile", profile, "--max-tris", str(max_tris), "--forward-axis", fwd]
    if resolved_tier:
        cmd.extend(["--detail-tier", resolved_tier])
    if high_poly:
        cmd.append("--high-poly")
    if fast:
        cmd.append("--fast")
    if ortho_grid:
        cmd.append("--ortho-grid")
    if snapshot_iteration:
        cmd.append("--snapshot-iteration")
    return cmd


def _load_skills_catalog() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    skills_dir = PLUGIN_SRC_DIR / "skills"
    if skills_dir.is_dir():
        for sk in sorted(skills_dir.iterdir()):
            md = sk / "SKILL.md"
            if md.is_file():
                out.append({"name": sk.name, "path": str(md), "content": md.read_text(encoding="utf-8")})
    rules_md = PLUGIN_SRC_DIR / "rules" / "AGENTS.md"
    if rules_md.is_file():
        out.append({"name": "rules/AGENTS.md (Always-On)", "path": str(rules_md), "content": rules_md.read_text(encoding="utf-8")})
    return out


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _handle_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        client_q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=128)
        with _EVENTS_LOCK:
            _SSE_CLIENTS.append(client_q)
        try:
            hello = json.dumps({"ts": time.time(), "version": __version__})
            self.wfile.write(f"event: hello\ndata: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    ev_type, payload = client_q.get(timeout=10.0)
                    msg = f"event: {ev_type}\ndata: {json.dumps(payload)}\n\n"
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    with _JOBS_LOCK:
                        run_n = sum(1 for j in _JOBS.values() if j.get("status") == "running")
                    hb = json.dumps({"ts": time.time(), "running_jobs": run_n})
                    self.wfile.write(f"event: heartbeat\ndata: {hb}\n\n".encode("utf-8"))
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            with _EVENTS_LOCK:
                if client_q in _SSE_CLIENTS:
                    _SSE_CLIENTS.remove(client_q)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if route in ("/", "/index.html"):
            html = (UI_DIR / "index.html").read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(html)
            return

        if route == "/api/events":
            self._handle_sse()
            return

        if route == "/api/live-activity":
            with _EVENTS_LOCK:
                evs = list(reversed(_ACTIVITY_EVENTS[-80:]))
            with _JOBS_LOCK:
                running = [_serialize_job(j, include_logs=False) for j in _JOBS.values() if j.get("status") == "running"]
            self._send_json({"ok": True, "ts": time.time(), "events": evs, "running_jobs": running})
            return

        if route == "/api/git/status":
            self._send_json({"ok": True, "git": _collect_git_status()})
            return

        if route == "/api/export-audit":
            ad = (qs.get("asset_dir") or [""])[0]
            raw_glb = (qs.get("glb") or [""])[0]
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            p_ad = Path(ad).resolve()
            glb_res = audit_asset_glb(p_ad, glb_path=Path(raw_glb).resolve() if raw_glb else None)
            pbr_res = audit_asset_pbr(p_ad)
            self._send_json({"ok": True, "asset_dir": str(p_ad), "glb_audit": glb_res, "pbr_audit": pbr_res})
            return

        if route == "/api/doctor":
            doc = run_doctor()
            doc["ai_clis"] = detect_ai_clis()
            doc["version"] = __version__
            self._send_json(doc)
            return

        if route == "/api/assets":
            self._send_json({"assets": discover_assets()})
            return

        if route == "/api/skills":
            self._send_json({"skills": _load_skills_catalog()})
            return

        if route == "/api/subcategories":
            kind_q = (qs.get("kind") or [""])[0] or None
            self._send_json({"ok": True, "subcategories": list_subcategories(kind_q)})
            return

        if route == "/api/review/history":
            ad = (qs.get("asset_dir") or [""])[0]
            if not ad or not Path(ad).is_dir():
                self._send_json({"error": "Asset directory not found"}, status=404)
                return
            hist = load_review_history(ad)
            hist["session_status"] = _lean_session_status(hist, hist.get("config") or get_review_config(ad))
            self._send_json(hist)
            return

        if route == "/api/review/prompt":
            ad = (qs.get("asset_dir") or [""])[0]
            if not ad or not Path(ad).is_dir():
                self._send_json({"error": "Asset directory not found"}, status=404)
                return
            self._send_json({"ok": True, "prompt": build_next_iteration_prompt(ad)})
            return

        if route == "/api/jobs":
            jid = (qs.get("id") or [""])[0]
            with _JOBS_LOCK:
                if jid and jid in _JOBS:
                    self._send_json(_serialize_job(_JOBS[jid], include_logs=True))
                else:
                    self._send_json({"jobs": [_serialize_job(j, include_logs=False) for j in list(_JOBS.values())[-20:]]})
            return

        if route == "/api/file":
            raw_p = (qs.get("path") or [""])[0]
            p = Path(raw_p)
            if not raw_p or not _is_safe_local_file(p):
                self._send_json({"error": "File access denied or not found"}, status=404)
                return
            data = p.read_bytes()
            ext_low = p.suffix.lower()
            if ext_low == ".glb":
                mime = "model/gltf-binary"
            elif ext_low == ".gltf":
                mime = "model/gltf+json"
            elif ext_low == ".obj":
                mime = "text/plain; charset=utf-8"
            else:
                mime, _ = mimetypes.guess_type(str(p))
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        route = urllib.parse.urlparse(self.path).path
        body = self._read_body()

        if route == "/api/workspace":
            ws = str(body.get("workspace_dir") or "").strip()
            roots = _register_workspace_root(ws)
            _broadcast_event("assets_changed", {"ts": time.time(), "workspace_dir": ws})
            self._send_json({"ok": True, "workspace_dir": _ACTIVE_WORKSPACE_DIR, "scan_roots": roots})
            return

        if route == "/api/roblox-handoff":
            asset_dir_raw = str(body.get("asset_dir") or "").strip()
            if not asset_dir_raw:
                self._send_json({"ok": False, "error": "asset_dir is required"}, status=400)
                return
            ws_raw = str(body.get("workspace_dir") or _ACTIVE_WORKSPACE_DIR or "").strip()
            ws_path = Path(ws_raw).resolve() if ws_raw else None
            res = stage_roblox_asset_handoff(Path(asset_dir_raw), ws_path)
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if route == "/api/jobs/cancel":
            jid = str(body.get("id") or "").strip()
            res = _cancel_job(jid)
            self._send_json(res, status=200 if res.get("ok") else 404)
            return

        if route == "/api/git/pull":
            res = _pull_git_clean_main()
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if route == "/api/generate":
            raw_name = str(body.get("name") or "custom_asset").strip()
            slug = slugify(raw_name)
            title = str(body.get("title") or raw_name.replace("_", " ").title()).strip()
            kind = str(body.get("kind") or "prop")
            raw_sub = body.get("subcategory")
            subcategory = str(raw_sub).strip() if raw_sub not in (None, "", "auto") else None
            raw_ugc = body.get("ugc_type")
            ugc_type = str(raw_ugc).strip() if raw_ugc not in (None, "", "auto") else None
            c_kind = canonical_kind(kind)
            hp_on = bool(body.get("high_poly_uncapped", False))
            include_botanics = bool(body.get("include_botanics", False))
            include_roads = bool(body.get("include_roads", False))
            generate_lods = bool(body.get("generate_lods", False))
            generate_variants = bool(body.get("generate_variants", False))
            raw_tier = body.get("detail_tier")
            detail_tier = normalize_detail_tier(raw_tier, high_poly=hp_on)
            detail_overrides = normalize_detail_overrides(body.get("detail_overrides"))
            raw_ref_urls = body.get("reference_urls")
            web_research_on = bool(body.get("allow_web_research", False) or raw_ref_urls)
            raw_profile = str(body.get("profile") or "auto")
            if raw_profile == "auto":
                if c_kind == "ugc":
                    qa_profile = "roblox-ugc"
                elif hp_on or kind in ("building", "arch") or c_kind == "building":
                    qa_profile = "game"
                else:
                    qa_profile = "roblox"
            else:
                qa_profile = raw_profile
            raw_bake_res = body.get("bake_res")
            bake_res = int(raw_bake_res) if raw_bake_res not in (None, "") else (1024 if c_kind in ("ugc", "retexture") else 2048)
            prompt = str(body.get("prompt") or title).strip()
            meth = resolve_methodology(kind, subcategory=subcategory or ugc_type, prompt=prompt)
            raw_len = body.get("length_m")
            length_m = float(raw_len) if raw_len not in (None, "") else (0.35 if c_kind == "ugc" else meth.default_length_m)
            source_blend = str(body.get("source_blend") or "").strip() or None
            target_object = str(body.get("target_object") or "").strip() or None
            in_place = bool(body.get("in_place", True))
            textures_out_dir = str(body.get("textures_out_dir") or "").strip() or None
            engine = str(body.get("engine") or "parametric")
            ortho_grid = bool(body.get("ortho_blueprint_grid", False))
            review_loop = dict(body.get("review_loop")) if isinstance(body.get("review_loop"), dict) else None
            rate_to_ten = body.get("rate_to_ten")
            if rate_to_ten is True:
                review_loop = review_loop or {}
                if review_loop.get("enabled") is not False:
                    review_loop["enabled"] = True
                review_loop["strict_ten"] = True
                review_loop["target_score"] = 10.0
            parent_dir = Path(str(body.get("parent_dir") or EXAMPLES_DIR)).resolve()
            asset_dir = parent_dir / slug
            asset_dir.mkdir(parents=True, exist_ok=True)

            staged_refs: list[dict[str, Any]] = []
            for r_item in body.get("references") or []:
                fn = str(r_item.get("filename") or "ref.png")
                vw = str(r_item.get("view") or "auto")
                proj = str(r_item.get("projection") or "auto")
                lens_val = r_item.get("lens_mm")
                lens_mm = float(lens_val) if lens_val not in (None, "", 0, "auto") else None
                durl = str(r_item.get("data_url") or "")
                if durl:
                    staged_refs.append(
                        save_uploaded_reference(asset_dir, fn, durl, view=vw, projection=proj, lens_mm=lens_mm)
                    )

            ref_sub = asset_dir / "references"
            if ref_sub.is_dir() and not staged_refs:
                for rf in sorted(ref_sub.iterdir()):
                    if rf.is_file() and rf.suffix.lower() in (".png", ".jpg", ".jpeg"):
                        staged_refs.append(analyze_reference_image(rf))

            created = generate_parametric_scripts(
                asset_dir,
                slug=slug,
                title=title,
                kind=kind,
                subcategory=meth.subcategory,
                ugc_type=ugc_type,
                prompt=prompt,
                length_m=length_m,
                references=staged_refs,
                reference_urls=raw_ref_urls,
                allow_web_research=web_research_on,
                profile=qa_profile,
                bake_res=bake_res,
                ortho_blueprint_grid=ortho_grid,
                review_loop=review_loop,
                rate_to_ten=True if rate_to_ten is True else None,
                high_poly_uncapped=hp_on,
                include_botanics=include_botanics,
                include_roads=include_roads,
                generate_lods=generate_lods,
                generate_variants=generate_variants,
                detail_tier=detail_tier,
                detail_overrides=detail_overrides,
                source_blend=source_blend,
                target_object=target_object,
                in_place=in_place,
                textures_out_dir=textures_out_dir,
            )
            handoff = build_agent_handoff_prompt(asset_dir, subcategory=meth.subcategory)

            if engine == "handoff":
                self._send_json(
                    {
                        "ok": True,
                        "mode": "handoff",
                        "created": created,
                        "handoff_prompt": handoff,
                        "options": {
                            "subcategory": meth.subcategory,
                            "ugc_type": ugc_type or (meth.subcategory if c_kind == "ugc" else None),
                            "qa_profile": qa_profile,
                            "include_botanics": include_botanics,
                            "include_roads": include_roads,
                            "generate_lods": generate_lods,
                            "generate_variants": generate_variants,
                            "detail_tier": detail_tier,
                            "detail_overrides": detail_overrides,
                            "high_poly_uncapped": hp_on,
                        },
                    }
                )
                return

            steps: list[tuple[str, list[str], str]] = []
            if engine in ("claude", "codex", "gemini", "auto_ai"):
                ai_cmd = build_ai_cli_invocation("auto" if engine == "auto_ai" else engine, asset_dir)
                if ai_cmd:
                    steps.append((f"AI Agent Synthesis ({engine})", ai_cmd, str(asset_dir)))
                else:
                    self._send_json(
                        {
                            "ok": False,
                            "error": f"AI CLI '{engine}' was not detected on this PC. Use 'Instant Parametric Generator' or copy the AI Handoff Prompt into Antigravity / Cursor!",
                            "handoff_prompt": handoff,
                        },
                        status=400,
                    )
                    return
            else:
                blender_exe = find_blender_exe()
                if not blender_exe and kind != "cad":
                    self._send_json(
                        {"ok": False, "error": "Blender 5.2+ not detected yet — click 'Locate blender.exe' in Environment Doctor first."},
                        status=400,
                    )
                    return
                build_script = created["build_script"]
                if c_kind == "retexture":
                    if not source_blend:
                        self._send_json(
                            {"ok": False, "error": "Retexture requires a Source .blend Path (or use AI Handoff mode).", "handoff_prompt": handoff},
                            status=400,
                        )
                        return
                    rx_args: list[str] = []
                    if target_object:
                        rx_args.extend(["--object", target_object])
                    if textures_out_dir:
                        rx_args.extend(["--textures-dir", textures_out_dir])
                    rx_args.append("--in-place" if in_place else "--no-in-place")
                    rx_args.extend(["--res", str(bake_res)])
                    steps.append(
                        (
                            f"In-Place Retexture & Bake ({target_object or 'Active Mesh'})",
                            build_safe_blender_bake_cmd(
                                blender_exe,
                                build_script,
                                blend_file=source_blend,
                                extra_script_args=rx_args,
                            ),
                            str(asset_dir),
                        )
                    )
                    job_id = _start_chained_job(
                        f"Retexture: {title}",
                        steps,
                        use_gpu_lock=True,
                        env_override=build_safe_cycles_env(detail_tier=detail_tier),
                    )
                    self._send_json({"ok": True, "mode": "job", "job_id": job_id, "created": created, "handoff_prompt": handoff})
                    return
                iter_enabled = bool((review_loop or {}).get("enabled", False))
                steps.append(
                    (
                        "10-View Visual & Multi-Ref QA Gate",
                        _build_qa_cmd(
                            build_script,
                            qa_profile,
                            "+Y",
                            ortho_grid=ortho_grid,
                            snapshot_iteration=iter_enabled,
                            max_tris=(0 if hp_on else (4000 if qa_profile == "roblox-ugc" else 300000)),
                            high_poly=hp_on,
                            detail_tier=detail_tier,
                        ),
                        str(REPO_ROOT),
                    )
                )
                if created.get("bake_script") and blender_exe:
                    steps.append(
                        (
                            _bake_step_label(generate_variants, generate_lods),
                            build_safe_blender_bake_cmd(blender_exe, created["bake_script"]),
                            str(asset_dir),
                        )
                    )

            jid = _start_chained_job(
                f"Generate 3D Asset: {title}",
                steps,
                use_gpu_lock=(engine == "parametric"),
                env_override=build_safe_cycles_env(
                    generate_lods=generate_lods,
                    generate_variants=generate_variants,
                    detail_tier=detail_tier,
                ),
            )
            self._send_json({"ok": True, "job_id": jid, "slug": slug, "created": created, "handoff_prompt": handoff})
            return

        if route == "/api/upload-reference":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            added = []
            for r_item in body.get("references") or []:
                fn = str(r_item.get("filename") or "ref.png")
                vw = str(r_item.get("view") or "auto")
                proj = str(r_item.get("projection") or "auto")
                lens_val = r_item.get("lens_mm")
                lens_mm = float(lens_val) if lens_val not in (None, "", 0, "auto") else None
                durl = str(r_item.get("data_url") or "")
                if durl:
                    added.append(save_uploaded_reference(target_dir, fn, durl, view=vw, projection=proj, lens_mm=lens_mm))
            sync_references_into_spec(target_dir, added)
            self._send_json({"ok": True, "added": added, "handoff_prompt": build_agent_handoff_prompt(target_dir)})
            return

        if route == "/api/review/config":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            sess_budget_val = (
                body.get("max_iterations_per_session")
                if body.get("max_iterations_per_session") is not None
                else body.get("session_budget")
            )
            cfg = set_review_config(
                target_dir,
                enabled=body.get("enabled"),
                target_score=body.get("target_score"),
                max_iterations=body.get("max_iterations"),
                max_iterations_per_session=sess_budget_val,
                plateau_patience=body.get("plateau_patience"),
                require_zero_qa_errors=body.get("require_zero_qa_errors"),
                require_zero_qa_warnings=body.get("require_zero_qa_warnings"),
                strict_ten=body.get("strict_ten"),
                focus_notes=body.get("focus_notes"),
                high_poly_uncapped=body.get("high_poly_uncapped"),
                allow_web_research=body.get("allow_web_research"),
                reference_urls=body.get("reference_urls"),
                include_botanics=body.get("include_botanics"),
                include_roads=body.get("include_roads"),
                generate_lods=body.get("generate_lods"),
                generate_variants=body.get("generate_variants"),
                detail_tier=body.get("detail_tier"),
                detail_overrides=body.get("detail_overrides"),
            )
            updated_spec = _read_sibling_spec(str(target_dir))
            hist_now = load_review_history(target_dir)
            self._send_json(
                {
                    "ok": True,
                    "config": cfg,
                    "session_status": _lean_session_status(hist_now, cfg),
                    "spec_options": {
                        "include_botanics": bool(updated_spec.get("include_botanics", False)),
                        "include_roads": bool(updated_spec.get("include_roads", False)),
                        "generate_lods": bool(updated_spec.get("generate_lods", False)),
                        "generate_variants": bool(updated_spec.get("generate_variants", False)),
                        "detail_tier": str(updated_spec.get("detail_tier", "standard")),
                        "detail_overrides": dict(updated_spec.get("detail_overrides") or {}),
                        "high_poly_uncapped": bool(updated_spec.get("high_poly_uncapped", False)),
                        "allow_web_research": bool(updated_spec.get("allow_web_research", False)),
                    },
                    "handoff_prompt": build_agent_handoff_prompt(target_dir),
                    "next_iteration_prompt": build_next_iteration_prompt(target_dir),
                }
            )
            return

        if route == "/api/review/new-session":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            cfg_now = get_review_config(target_dir)
            raw_budget = body.get("budget")
            if raw_budget not in (None, ""):
                budget_val = max(1, int(raw_budget))
            else:
                cfg_budget = int(cfg_now.get("max_iterations_per_session") or 0)
                budget_val = cfg_budget if cfg_budget > 0 else 10
            reason = str(body.get("reason") or "user_modification").strip() or "user_modification"
            sess_full = start_new_review_session(target_dir, budget=budget_val, reason=reason)
            sess_clean = {k: v for k, v in sess_full.items() if k != "session_iterations"}
            hist_now = load_review_history(target_dir)
            hist_now["session_status"] = _lean_session_status(hist_now, cfg_now)
            self._send_json(
                {
                    "ok": True,
                    "session": sess_clean,
                    "session_status": hist_now["session_status"],
                    "history": hist_now,
                    "next_iteration_prompt": build_next_iteration_prompt(target_dir),
                }
            )
            return

        if route == "/api/review/snapshot":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            snap = snapshot_iteration_renders(target_dir, iteration=body.get("iteration"))
            self._send_json({"ok": True, "snapshot": snap})
            return

        if route == "/api/review/log":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            rating_val = body.get("honest_rating")
            entry = record_iteration_review(
                target_dir,
                honest_rating=float(rating_val) if rating_val not in (None, "") else None,
                rubric_scores=body.get("rubric_scores") if isinstance(body.get("rubric_scores"), dict) else None,
                summary=str(body.get("summary") or ""),
                strengths=body.get("strengths") or [],
                defects=body.get("defects") or [],
                snapshot_renders=bool(body.get("snapshot_renders", True)),
                iteration=body.get("iteration"),
                notes=str(body.get("notes") or ""),
            )
            hist_after = load_review_history(target_dir)
            hist_after["session_status"] = _lean_session_status(
                hist_after, hist_after.get("config") or get_review_config(target_dir)
            )
            self._send_json(
                {
                    "ok": True,
                    "entry": entry,
                    "session_status": hist_after["session_status"],
                    "history": hist_after,
                    "next_iteration_prompt": build_next_iteration_prompt(target_dir),
                }
            )
            return

        if route == "/api/install-ai":
            res = install_ai_integrations(
                antigravity=bool(body.get("antigravity", True)),
                claude_code=bool(body.get("claude_code", True)),
                workspace_dir=body.get("workspace_dir") or None,
            )
            self._send_json({"ok": True, "installed": res, "doctor": run_doctor()})
            return

        if route == "/api/set-blender":
            raw_exe = str(body.get("blender_exe") or "").strip()
            res = set_custom_blender_exe(raw_exe)
            status = 200 if res.get("ok") else 400
            res["doctor"] = run_doctor()
            self._send_json(res, status=status)
            return

        if route == "/api/browse-blender":
            picked = ""
            if platform.system() == "Windows":
                ps_cmd = (
                    "Add-Type -AssemblyName System.Windows.Forms; "
                    "$f = New-Object System.Windows.Forms.OpenFileDialog; "
                    "$f.Title = 'Select blender.exe (Blender 5.2+ Recommended)'; "
                    "$f.Filter = 'Blender Executable (blender.exe)|blender.exe|Executables (*.exe)|*.exe|All Files (*.*)|*.*'; "
                    "if ($f.ShowDialog() -eq 'OK') { Write-Output $f.FileName }"
                )
                cp = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps_cmd], capture_output=True, text=True, check=False)
                picked = (cp.stdout or "").strip()
            if not picked:
                self._send_json({"ok": False, "cancelled": True})
                return
            res = set_custom_blender_exe(picked)
            res["doctor"] = run_doctor()
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if route == "/api/analyze-ref":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            raw_kind = body.get("kind")
            kind_val = str(raw_kind).strip() if raw_kind not in (None, "", "auto") else None
            raw_nb = body.get("use_nanobanana") if body.get("use_nanobanana") is not None else body.get("nanobanana")
            use_nanobanana = bool(raw_nb) if raw_nb is not None else False
            include_depth = bool(body.get("include_depth", False))
            raw_turn = body.get("generate_turnaround") if body.get("generate_turnaround") is not None else body.get("turnaround")
            generate_turnaround = bool(raw_turn) if raw_turn is not None else False
            nb_model = str(body.get("nanobanana_model") or DEFAULT_NANOBANANA_IMAGE_MODEL).strip() or DEFAULT_NANOBANANA_IMAGE_MODEL
            prompt_val = str(body.get("prompt") or "").strip()
            import_depth_maps = body.get("import_depth_maps") if isinstance(body.get("import_depth_maps"), dict) else None
            import_normal_maps = body.get("import_normal_maps") if isinstance(body.get("import_normal_maps"), dict) else None

            summary = analyze_references_dir(
                target_dir,
                kind=kind_val,
                use_nanobanana=use_nanobanana,
                nanobanana_model=nb_model,
                include_depth=include_depth,
                generate_turnaround=generate_turnaround,
                prompt=prompt_val,
                import_depth_maps=import_depth_maps,
                import_normal_maps=import_normal_maps,
            )
            if (target_dir / "asset_spec.json").is_file():
                updated = []
                for item in summary.get("references") or []:
                    if item.get("source") and Path(item["source"]).is_file():
                        meta = analyze_reference_image(Path(item["source"]))
                        for k_prop in ("suggested_role", "depth_path", "normal_path", "relief_sheet_path"):
                            if item.get(k_prop):
                                meta[k_prop] = item[k_prop]
                        updated.append(meta)
                if updated:
                    sync_references_into_spec(target_dir, updated)
            self._send_json(
                {
                    "ok": True,
                    "analysis": summary,
                    "options": {
                        "kind": summary.get("kind"),
                        "use_nanobanana": use_nanobanana,
                        "nanobanana_model": nb_model,
                        "include_depth": include_depth,
                        "generate_turnaround": generate_turnaround,
                    },
                }
            )
            return

        if route == "/api/brief":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            brief_data = build_asset_brief(
                target_dir,
                kind=body.get("kind"),
                subcategory=body.get("subcategory"),
                prompt=str(body.get("prompt") or ""),
                ugc_type=body.get("ugc_type"),
                run_ref_analysis=(target_dir / "references").is_dir(),
            )
            self._send_json({"ok": True, "brief": brief_data, "handoff_prompt": build_agent_handoff_prompt(target_dir)})
            return

        if route == "/api/scaffold":
            kind = str(body.get("kind") or "prop")
            name = str(body.get("name") or "new_asset")
            parent = str(body.get("parent_dir") or EXAMPLES_DIR)
            res = scaffold_asset(
                kind,
                name,
                parent,
                subcategory=body.get("subcategory"),
                prompt=str(body.get("prompt") or ""),
                ugc_type=body.get("ugc_type"),
                include_botanics=bool(body.get("include_botanics", False)),
                include_roads=bool(body.get("include_roads", False)),
                generate_lods=bool(body.get("generate_lods", False)),
                generate_variants=bool(body.get("generate_variants", False)),
                detail_tier=normalize_detail_tier(body.get("detail_tier")),
                detail_overrides=normalize_detail_overrides(body.get("detail_overrides")),
            )
            self._send_json({"ok": True, "created": res})
            return

        if route == "/api/open-blender":
            target = str(body.get("path") or "")
            blender_exe = find_blender_exe()
            if not blender_exe:
                self._send_json({"ok": False, "error": "Blender 5.2+ executable not found"}, status=400)
                return
            p = Path(target)
            if p.is_file() and p.suffix.lower() == ".blend":
                subprocess.Popen([blender_exe, str(p)])
                self._send_json({"ok": True, "launched": str(p)})
                return
            if p.is_file() and p.suffix.lower() == ".py":
                subprocess.Popen([blender_exe, "-P", str(p)])
                self._send_json({"ok": True, "launched": str(p)})
                return
            self._send_json({"ok": False, "error": f"Cannot open {target}"}, status=400)
            return

        if route == "/api/run-qa":
            asset_path = str(body.get("path") or "")
            spec = _read_sibling_spec(asset_path)
            profile = str(body.get("profile") or "auto")
            fwd = str(body.get("forward_axis") or "+Y")
            fast = bool(body.get("fast", False))
            ortho_grid = bool(body.get("ortho_grid", False))
            snap_iter = bool(body.get("snapshot_iteration", False))
            high_poly = bool(body.get("high_poly", spec.get("high_poly_uncapped", False)))
            raw_mt = body.get("max_tris")
            default_mt = 4000 if (profile == "roblox-ugc" or spec.get("qa_profile") == "roblox-ugc") else 300000
            max_tris = int(raw_mt) if raw_mt is not None else (0 if high_poly else default_mt)
            raw_tier = body.get("detail_tier")
            detail_tier = normalize_detail_tier(
                raw_tier if raw_tier is not None else spec.get("detail_tier"),
                high_poly=high_poly if (raw_tier is None and "detail_tier" not in spec) else False,
            )
            jid = _start_chained_job(
                f"10-View QA + Multi-Ref Comparison ({Path(asset_path).name})",
                [
                    (
                        f"Run {'Fast ' if fast else ''}QA (Detail: {detail_tier})",
                        _build_qa_cmd(
                            asset_path,
                            profile,
                            fwd,
                            fast=fast,
                            ortho_grid=ortho_grid,
                            snapshot_iteration=snap_iter,
                            max_tris=max_tris,
                            high_poly=high_poly,
                            detail_tier=detail_tier,
                        ),
                        str(REPO_ROOT),
                    )
                ],
            )
            self._send_json({"ok": True, "job_id": jid})
            return

        if route == "/api/run-bake":
            bake_path = str(body.get("path") or "")
            blender_exe = find_blender_exe()
            if not blender_exe or not Path(bake_path).is_file():
                self._send_json({"ok": False, "error": "Blender 5.2+ or bake script not found"}, status=400)
                return
            spec = _read_sibling_spec(bake_path)
            threads = body.get("threads")
            device = str(body.get("device") or "auto")
            cooldown = float(body.get("cooldown") if body.get("cooldown") is not None else 1.0)
            tile_size = int(body.get("tile_size") if body.get("tile_size") is not None else 512)
            user_addons = bool(body.get("user_addons", False))
            no_lock = bool(body.get("no_lock", False))
            gen_lods = bool(body["generate_lods"]) if body.get("generate_lods") is not None else bool(spec.get("generate_lods", False))
            gen_variants = bool(body["generate_variants"]) if body.get("generate_variants") is not None else bool(spec.get("generate_variants", False))
            raw_tier = body.get("detail_tier")
            detail_tier = normalize_detail_tier(raw_tier if raw_tier is not None else spec.get("detail_tier"))
            step_lbl = _bake_step_label(gen_variants, gen_lods)
            jid = _start_chained_job(
                f"{step_lbl} — {Path(bake_path).parent.name}",
                [
                    (
                        step_lbl,
                        build_safe_blender_bake_cmd(blender_exe, bake_path, threads=threads, user_addons=user_addons),
                        str(Path(bake_path).parent),
                    )
                ],
                use_gpu_lock=not no_lock,
                env_override=build_safe_cycles_env(
                    threads=threads,
                    device=device,
                    cooldown=cooldown,
                    tile_size=tile_size,
                    generate_lods=gen_lods,
                    generate_variants=gen_variants,
                    detail_tier=detail_tier,
                ),
            )
            self._send_json({"ok": True, "job_id": jid})
            return

        self._send_json({"error": "Unknown endpoint"}, status=404)


def _open_native_app_window(url: str) -> None:
    if platform.system() == "Windows":
        app_browsers = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for exe in app_browsers:
            if exe.is_file():
                subprocess.Popen([str(exe), f"--app={url}", "--window-size=1520,960"])
                return
    webbrowser.open(url)


def launch_studio(host: str = "127.0.0.1", port: int = 8765, open_window: bool = True) -> None:
    srv = None
    chosen_port = port
    for candidate in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer((host, candidate), StudioHandler)
            chosen_port = candidate
            break
        except OSError:
            continue
    if srv is None:
        raise RuntimeError(f"Could not bind Studio server near port {port}")

    url = f"http://{host}:{chosen_port}"
    print(f"[Velum Forge Studio v{__version__}] Running at {url} (Ctrl+C to stop)")
    if open_window:
        threading.Timer(0.45, _open_native_app_window, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[Velum Forge Studio] Shutting down.")
        srv.server_close()
