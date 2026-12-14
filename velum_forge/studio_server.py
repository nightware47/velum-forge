"""Velum Forge Studio — Live Mission Control Backend, AI Watcher, SSE Telemetry, v2.2 Inspector & GitHub Sync."""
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
import urllib.error
import urllib.parse
import urllib.request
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
from .brief import analyze_references_dir, build_asset_brief
from .doctor import (
    find_blender_exe,
    find_venv_python,
    get_design_output_dir,
    install_ai_integrations,
    install_onnx_runtime,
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
from .references import (
    analyze_reference_image,
    normalize_detail_overrides,
    normalize_detail_tier,
    save_uploaded_reference,
    sync_references_into_spec,
)
from .review import (
    build_next_iteration_prompt,
    detect_iteration_plateau,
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
from .autofit import run_zero_token_autofit
from .scaffold import scaffold_asset
from .verify import (
    dinov2_status,
    format_compact_defect_ticket,
    load_verify_summary,
    local_onnx_scorers_status,
    normalize_verification_mode,
    run_software_verify,
)

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_PROCS: dict[str, subprocess.Popen[str]] = {}

_EXTRA_ROOTS_LOCK = threading.Lock()
_EXTRA_SCAN_ROOTS: list[Path] = []
_ACTIVE_WORKSPACE_DIR: str | None = None

_EVENTS_LOCK = threading.Lock()
_SSE_CLIENTS: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
_ACTIVITY_EVENTS: list[dict[str, Any]] = []
_EVENT_SEQ = 0
_MAX_ACTIVITY_EVENTS = 250

_AGENT_LOCK = threading.Lock()
_AGENT_TELEMETRY: dict[str, Any] = {
    "active": False,
    "source": "velum-code-2",
    "thread_title": "",
    "bot": "",
    "phase": "idle",
    "active_tool": "",
    "detail": "",
    "workspace": "",
    "updated_at": 0.0,
}

_PROCESS_CACHE_LOCK = threading.Lock()
_PROCESS_CACHE: dict[str, Any] = {"ts": 0.0, "processes": []}

_MONITOR_LOCK = threading.Lock()
_MONITOR_STARTED = False
_FILE_SNAPSHOT: dict[str, tuple[float, int]] = {}
_ASSET_LAST_TOUCHED: dict[str, float] = {}

_GITHUB_REPO = "velumix/velum-forge"
_GIT_REMOTE_CACHE: dict[str, Any] = {"ts": 0.0, "etag": "", "data": None, "recent_commits": []}
_AUTO_UPDATE_LOCK = threading.Lock()
_AUTO_UPDATER_STARTED = False
_AUTO_UPDATE_STATE: dict[str, Any] = {
    "enabled": os.environ.get("VELUM_FORGE_AUTO_UPDATE", "1").strip().lower() not in ("0", "false", "off"),
    "interval_s": 120,
    "last_checked_ts": 0.0,
    "last_updated_ts": 0.0,
    "last_updated_sha": "",
    "last_updated_short": "",
    "last_updated_subject": "",
    "deferred_reason": "",
    "updating_now": False,
}

_WATCH_IGNORE_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_LIVE_MESH_EXTS = {".glb", ".gltf", ".obj"}

_LIVE_PREVIEW_LOCK = threading.Lock()
_LIVE_PREVIEW_STATE: dict[str, Any] = {
    "auto_build": os.environ.get("VELUM_FORGE_LIVE_PREVIEW", "1").strip().lower() not in ("0", "false", "off"),
    "building_dirs": set(),
    "pending_rebuilds": {},  # asset_dir -> {"script": str, "blend": str, "due_at": float}
    "last_error": {},  # asset_dir -> str
    "last_parts": {},  # asset_dir -> list[str]
}


def _broadcast_event(event_type: str, payload: dict[str, Any]) -> None:
    """Push a real-time event to all connected SSE Mission Control clients."""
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
    rel_path: str = "",
    abs_path: str = "",
    action: str = "modified",
    is_image: bool = False,
) -> dict[str, Any]:
    global _EVENT_SEQ
    now = time.time()
    with _EVENTS_LOCK:
        _EVENT_SEQ += 1
        ev = {
            "id": _EVENT_SEQ,
            "ts": now,
            "kind": kind,
            "action": action,
            "asset_name": asset_name,
            "asset_dir": asset_dir,
            "rel_path": rel_path,
            "abs_path": abs_path,
            "summary": summary,
            "is_image": is_image,
        }
        _ACTIVITY_EVENTS.append(ev)
        if len(_ACTIVITY_EVENTS) > _MAX_ACTIVITY_EVENTS:
            del _ACTIVITY_EVENTS[: len(_ACTIVITY_EVENTS) - _MAX_ACTIVITY_EVENTS]
    if asset_dir:
        _ASSET_LAST_TOUCHED[asset_dir] = now
    _broadcast_event("activity", ev)
    return ev


def _classify_asset_file(rel_posix: str) -> tuple[str, bool]:
    low = rel_posix.lower()
    ext = Path(low).suffix
    is_img = ext in _IMAGE_EXTS
    if "references/depth_normal/" in low or "references/parts/" in low or low.endswith("ref_analysis.json"):
        return ("ref_analysis", is_img)
    if "reviews/" in low or low.endswith("review_history.json") or "iteration_progression" in low:
        return ("review", is_img)
    if "qa_report" in low or "qa_contact" in low or "contact_sheet" in low or "ref_comparison" in low or ".qa-out/" in low:
        return ("qa", is_img)
    if low.startswith("textures/") and is_img:
        return ("texture", True)
    if (low.startswith("renders/") or low.startswith("previews/")) and is_img:
        return ("render", True)
    if low.startswith("references/") and is_img:
        return ("reference", True)
    if ext == ".py":
        return ("code", False)
    if ext in (".blend", ".glb", ".gltf", ".fbx", ".step", ".stp", ".obj", ".stl"):
        return ("mesh", False)
    if low.endswith(("asset_spec.json", "asset_brief.json", "proportion_sheet.md", "variants_and_lods_report.json")):
        return ("spec", False)
    return ("file", is_img)


def _register_workspace_root(workspace_path: str | None) -> list[str]:
    """Register an active Velum Code 2 workspace (and its assets/models subdir if any) for live scanning."""
    global _ACTIVE_WORKSPACE_DIR
    if not workspace_path:
        return [str(p) for p in _default_scan_roots()]
    p = Path(workspace_path).expanduser()
    if not p.is_dir():
        return [str(r) for r in _default_scan_roots()]
    rp = p.resolve()
    _ACTIVE_WORKSPACE_DIR = str(rp)
    candidates: list[Path] = []
    for sub in (rp / "assets" / "models", rp / "examples", rp):
        if sub.is_dir() and sub.resolve() not in candidates:
            candidates.append(sub.resolve())
    with _EXTRA_ROOTS_LOCK:
        for cand in candidates:
            if cand not in _EXTRA_SCAN_ROOTS:
                _EXTRA_SCAN_ROOTS.append(cand)
    return [str(r) for r in _default_scan_roots()]


def _default_scan_roots() -> list[Path]:
    roots: list[Path] = [EXAMPLES_DIR]
    vf_assets = REPO_ROOT / "assets" / "models"
    if vf_assets.is_dir() and vf_assets not in roots:
        roots.append(vf_assets)

    with _EXTRA_ROOTS_LOCK:
        for r in _EXTRA_SCAN_ROOTS:
            if r.is_dir() and r not in roots:
                roots.append(r)

    ws_env = os.environ.get("VELUM_WORKSPACE_DIR", "").strip()
    if ws_env and Path(ws_env).is_dir():
        ws_p = Path(ws_env).resolve()
        for cand in (ws_p / "assets" / "models", ws_p / "examples", ws_p):
            if cand.is_dir() and cand not in roots:
                roots.append(cand)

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
    return roots


def _allowed_roots() -> list[Path]:
    roots = _default_scan_roots() + [REPO_ROOT, get_design_output_dir()]
    for r in list(roots):
        qa_parent = r.parent.parent / ".qa-out" if r.name == "models" else r.parent / ".qa-out"
        if qa_parent.is_dir() and qa_parent not in roots:
            roots.append(qa_parent)
        qa_self = r / ".qa-out"
        if qa_self.is_dir() and qa_self not in roots:
            roots.append(qa_self)
    return [p.resolve() for p in roots if p.exists()]


def _is_safe_local_file(p: Path) -> bool:
    try:
        rp = p.resolve()
        if not rp.is_file():
            return False
        return any(rp == root or root in rp.parents for root in _allowed_roots())
    except Exception:
        return False


def _iter_asset_dirs() -> list[tuple[str, Path]]:
    """Return `(source_label, resolved_asset_dir)` pairs for all discovered assets."""
    out: list[tuple[str, Path]] = []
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
        # Check if root itself is an asset directory (e.g. opened directly in Velum Code 2)
        if (root / "asset_spec.json").is_file():
            rroot = root.resolve()
            if rroot not in seen_dirs:
                seen_dirs.add(rroot)
                out.append((source_label, rroot))
        try:
            subs = sorted(root.iterdir())
        except OSError:
            continue
        for sub in subs:
            if not sub.is_dir() or sub.name.startswith((".", "_")) or sub.name in _WATCH_IGNORE_DIRS:
                continue
            rsub = sub.resolve()
            if rsub in seen_dirs:
                continue
            has_spec = (rsub / "asset_spec.json").is_file()
            has_py = any(rsub.glob("build_*.py")) or any(rsub.glob("bake_*.py"))
            has_blend = any(rsub.glob("*.blend"))
            if not (has_spec or has_py or has_blend):
                # Also match plain python files inside EXAMPLES_DIR / assets/models
                if root == EXAMPLES_DIR or root.name == "models":
                    if not any(rsub.glob("*.py")):
                        continue
                else:
                    continue
            seen_dirs.add(rsub)
            out.append((source_label, rsub))
    return out


def _scan_asset_files(asset_dir: Path, max_depth: int = 3) -> list[tuple[Path, float, int]]:
    """Fast bounded walk of an asset directory returning `(path, mtime, size)`."""
    found: list[tuple[Path, float, int]] = []
    base_depth = len(asset_dir.parts)
    try:
        for cur_root, dirs, files in os.walk(asset_dir):
            cur_p = Path(cur_root)
            depth = len(cur_p.parts) - base_depth
            dirs[:] = [d for d in dirs if d not in _WATCH_IGNORE_DIRS and (depth < max_depth)]
            for fn in files:
                if fn.endswith((".blend1", ".blend2", ".tmp", ".pyc")):
                    continue
                fp = cur_p / fn
                try:
                    st = fp.stat()
                    found.append((fp, st.st_mtime, st.st_size))
                except OSError:
                    continue
    except OSError:
        pass
    return found


def _read_live_preview_info(
    asset_dir: Path,
    *,
    model_exports: list[dict[str, Any]] | None = None,
    build_script: Path | None = None,
    blend_file: Path | None = None,
) -> dict[str, Any]:
    """Return live 3D model preview status, mesh stats, part list, and revision history for `asset_dir`."""
    rsub = asset_dir.resolve()
    rsub_str = str(rsub)
    live_dir = rsub / ".velum_live"
    live_glb = live_dir / "live_preview.glb"
    meta_path = live_dir / "live_preview_meta.json"

    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                meta = loaded
        except Exception:
            meta = {}

    if build_script is None:
        cands = sorted(rsub.glob("build_*.py"))
        build_script = cands[0] if cands else None
    if blend_file is None:
        bcands = sorted(b for b in rsub.glob("*.blend") if not b.name.startswith("tmp_"))
        blend_file = bcands[0] if bcands else None

    fallback_model: str | None = None
    fallback_mtime = 0.0
    if model_exports:
        for item in model_exports:
            p_str = str(item.get("path") or "")
            if p_str and Path(p_str).suffix.lower() in _LIVE_MESH_EXTS and Path(p_str).is_file():
                fallback_model = p_str
                try:
                    fallback_mtime = Path(p_str).stat().st_mtime
                except OSError:
                    pass
                break
    else:
        for search_dir in (rsub / "exports", rsub / "baked", rsub):
            if not search_dir.is_dir():
                continue
            for ext in (".glb", ".gltf", ".obj"):
                cands = sorted(search_dir.glob(f"*{ext}"))
                if cands:
                    fallback_model = str(cands[0].resolve())
                    try:
                        fallback_mtime = cands[0].stat().st_mtime
                    except OSError:
                        pass
                    break
            if fallback_model:
                break

    has_live_glb = live_glb.is_file() and live_glb.stat().st_size > 12
    live_mtime = live_glb.stat().st_mtime if has_live_glb else 0.0

    # Pick whichever mesh is fresher (live preview GLB or an explicit fresh export)
    if has_live_glb and (not fallback_model or live_mtime >= fallback_mtime - 0.5):
        active_model = str(live_glb.resolve())
        active_mtime = live_mtime
        source_kind = "live_preview"
    elif fallback_model:
        active_model = fallback_model
        active_mtime = fallback_mtime
        source_kind = "export"
    else:
        active_model = None
        active_mtime = 0.0
        source_kind = "none"

    with _LIVE_PREVIEW_LOCK:
        building = rsub_str in _LIVE_PREVIEW_STATE["building_dirs"]
        auto_build = bool(_LIVE_PREVIEW_STATE["auto_build"])
        cached_err = str(_LIVE_PREVIEW_STATE["last_error"].get(rsub_str) or "")

    err_msg = str(meta.get("error") or cached_err or "")
    history = [
        h for h in (meta.get("history") or [])
        if isinstance(h, dict) and Path(str(h.get("path") or "")).is_file()
    ]
    return {
        "asset_dir": rsub_str,
        "asset_name": rsub.name,
        "building": building,
        "auto_build": auto_build,
        "can_build": bool(build_script or blend_file),
        "has_live_glb": has_live_glb,
        "source_kind": source_kind,
        "model_path": active_model,
        "mtime": active_mtime,
        "revision": int(meta.get("revision") or (1 if active_model else 0)),
        "stage_label": str(meta.get("stage_label") or (Path(active_model).name if active_model else "")),
        "build_ms": int(meta.get("build_ms") or 0),
        "total_verts": int(meta.get("total_verts") or 0),
        "total_tris": int(meta.get("total_tris") or 0),
        "object_count": int(meta.get("object_count") or 0),
        "parts": list(meta.get("parts") or []),
        "dimensions_m": meta.get("dimensions_m"),
        "dimensions_studs": meta.get("dimensions_studs"),
        "history": history,
        "error": err_msg,
        "updated_at": float(meta.get("updated_at") or active_mtime or 0.0),
    }


def _schedule_live_preview_rebuild(
    asset_dir: Path,
    *,
    script: Path | None = None,
    blend: Path | None = None,
    delay_s: float = 0.9,
) -> None:
    rsub = asset_dir.resolve()
    key = str(rsub)
    with _LIVE_PREVIEW_LOCK:
        if not _LIVE_PREVIEW_STATE["auto_build"]:
            return
        entry = _LIVE_PREVIEW_STATE["pending_rebuilds"].get(key) or {}
        if script and script.is_file():
            entry["script"] = str(script.resolve())
        if blend and blend.is_file():
            entry["blend"] = str(blend.resolve())
        entry["due_at"] = time.time() + max(0.2, delay_s)
        _LIVE_PREVIEW_STATE["pending_rebuilds"][key] = entry


def _flush_due_live_rebuilds() -> None:
    now = time.time()
    due: list[tuple[Path, str, str]] = []
    with _LIVE_PREVIEW_LOCK:
        if not _LIVE_PREVIEW_STATE["auto_build"]:
            _LIVE_PREVIEW_STATE["pending_rebuilds"].clear()
            return
        for key, item in list(_LIVE_PREVIEW_STATE["pending_rebuilds"].items()):
            if key in _LIVE_PREVIEW_STATE["building_dirs"]:
                continue
            if float(item.get("due_at") or 0.0) <= now:
                _LIVE_PREVIEW_STATE["pending_rebuilds"].pop(key, None)
                due.append((Path(key), str(item.get("script") or ""), str(item.get("blend") or "")))
    for adir, script_str, blend_str in due:
        _trigger_live_preview_build(
            adir,
            script=Path(script_str) if script_str else None,
            blend=Path(blend_str) if blend_str else None,
            reason="auto",
        )


def _trigger_live_preview_build(
    asset_dir: Path,
    *,
    script: Path | None = None,
    blend: Path | None = None,
    reason: str = "manual",
) -> dict[str, Any]:
    """Launch a single-flight headless Blender live GLB preview export in a background thread."""
    rsub = asset_dir.resolve()
    rsub_str = str(rsub)
    if not rsub.is_dir():
        return {"ok": False, "error": f"Asset directory not found: {rsub}"}

    if script is None:
        cands = sorted(rsub.glob("build_*.py"))
        script = cands[0] if cands else None
    if blend is None:
        bcands = sorted(b for b in rsub.glob("*.blend") if not b.name.startswith("tmp_"))
        blend = bcands[0] if bcands else None

    if not script and not blend:
        return {"ok": False, "error": "No build_*.py script or .blend file found in asset folder."}

    blender_exe = find_blender_exe()
    if not blender_exe:
        msg = "Blender executable not found (set Blender path in Doctor & Sync to enable live 3D rebuilds)."
        with _LIVE_PREVIEW_LOCK:
            _LIVE_PREVIEW_STATE["last_error"][rsub_str] = msg
        return {"ok": False, "error": msg}

    with _LIVE_PREVIEW_LOCK:
        if rsub_str in _LIVE_PREVIEW_STATE["building_dirs"]:
            return {"ok": True, "already_building": True, "live_preview": _read_live_preview_info(rsub)}
        _LIVE_PREVIEW_STATE["building_dirs"].add(rsub_str)
        _LIVE_PREVIEW_STATE["last_error"].pop(rsub_str, None)

    live_dir = rsub / ".velum_live"
    out_glb = live_dir / "live_preview.glb"
    meta_json = live_dir / "live_preview_meta.json"
    history_dir = live_dir / "history"
    exporter_script = Path(__file__).resolve().parent / "live_preview.py"

    # Prefer executing build script when explicitly changed or when no newer blend exists
    use_script = ""
    use_blend = ""
    if script and script.is_file() and (not blend or not blend.is_file() or script.stat().st_mtime >= blend.stat().st_mtime):
        use_script = str(script.resolve())
    elif blend and blend.is_file():
        use_blend = str(blend.resolve())
    elif script and script.is_file():
        use_script = str(script.resolve())

    source_label = Path(use_script or use_blend).name
    _broadcast_event(
        "live_model_building",
        {
            "asset_dir": rsub_str,
            "asset_name": rsub.name,
            "source_file": source_label,
            "reason": reason,
            "ts": time.time(),
        },
    )

    def _worker() -> None:
        cmd = [
            str(blender_exe),
            "--background",
            "--factory-startup",
            "--python",
            str(exporter_script),
            "--",
            "--asset-dir",
            rsub_str,
            "--out-glb",
            str(out_glb),
            "--meta-json",
            str(meta_json),
            "--history-dir",
            str(history_dir),
        ]
        if use_script:
            cmd.extend(["--script", use_script])
        elif use_blend:
            cmd.extend(["--blend", use_blend])

        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        try:
            proc = subprocess.run(
                cmd,
                cwd=rsub_str,
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
                creationflags=windows_creationflags(),
            )
            ok = proc.returncode == 0 and out_glb.is_file()
            err_text = ""
            if not ok:
                err_text = (proc.stderr or proc.stdout or f"Blender exited with {proc.returncode}").strip()[-1200:]
        except subprocess.TimeoutExpired:
            ok = False
            err_text = "Live 3D preview rebuild timed out after 180s."
        except Exception as exc:
            ok = False
            err_text = str(exc)

        with _LIVE_PREVIEW_LOCK:
            _LIVE_PREVIEW_STATE["building_dirs"].discard(rsub_str)
            prev_parts = list(_LIVE_PREVIEW_STATE["last_parts"].get(rsub_str) or [])
            if err_text:
                _LIVE_PREVIEW_STATE["last_error"][rsub_str] = err_text

        info = _read_live_preview_info(rsub)
        if ok and info.get("model_path"):
            cur_parts = [str(p.get("name") or "") for p in info.get("parts") or []]
            added_parts = [n for n in cur_parts if n and n not in prev_parts]
            with _LIVE_PREVIEW_LOCK:
                _LIVE_PREVIEW_STATE["last_parts"][rsub_str] = cur_parts
            info["added_parts"] = added_parts[:10]
            _record_activity(
                "mesh",
                f"Live 3D preview ready: {rsub.name} (rev #{info['revision']}, {info['total_tris']:,} tris, {info['object_count']} parts)",
                asset_name=rsub.name,
                asset_dir=rsub_str,
                rel_path=".velum_live/live_preview.glb",
                abs_path=str(info["model_path"]),
                action="live_preview",
            )
            _broadcast_event("live_model_updated", info)
            try:
                v_fast = run_software_verify(rsub, run_craft=False)
                if v_fast.get("ok"):
                    _broadcast_event("verify_updated", v_fast)
            except Exception:
                pass
            _broadcast_event("assets_changed", {"ts": time.time(), "asset_dir": rsub_str})
        else:
            info["error"] = info.get("error") or err_text or "Live 3D preview failed."
            _broadcast_event("live_model_error", info)

    threading.Thread(target=_worker, name=f"velum-live-3d-{rsub.name}", daemon=True).start()
    return {"ok": True, "building": True, "live_preview": _read_live_preview_info(rsub)}


def _poll_live_filesystem(initial: bool = False) -> None:
    """Scan asset directories & `.qa-out` for newly created or modified files and emit live SSE events."""
    asset_dirs = _iter_asset_dirs()
    current_keys: set[str] = set()
    changed_any = False

    for _src, adir in asset_dirs:
        adir_str = str(adir)
        aname = adir.name
        for fp, mtime, size in _scan_asset_files(adir, max_depth=3):
            key = str(fp)
            current_keys.add(key)
            prev = _FILE_SNAPSHOT.get(key)
            if prev is None:
                _FILE_SNAPSHOT[key] = (mtime, size)
                if not initial:
                    rel = fp.relative_to(adir).as_posix()
                    if rel.startswith(".velum_live/"):
                        if fp.name == "live_preview.glb":
                            _broadcast_event("live_model_updated", _read_live_preview_info(adir))
                        continue
                    kind, is_img = _classify_asset_file(rel)
                    _record_activity(
                        kind,
                        f"Created {rel} in {aname}",
                        asset_name=aname,
                        asset_dir=adir_str,
                        rel_path=rel,
                        abs_path=key,
                        action="created",
                        is_image=is_img,
                    )
                    if fp.suffix.lower() in _LIVE_MESH_EXTS:
                        _broadcast_event("live_model_updated", _read_live_preview_info(adir))
                    elif fp.name.startswith("build_") and fp.suffix.lower() == ".py":
                        _schedule_live_preview_rebuild(adir, script=fp)
                    elif fp.suffix.lower() == ".blend" and not fp.name.startswith("tmp_"):
                        _schedule_live_preview_rebuild(adir, blend=fp)
                    changed_any = True
            elif abs(prev[0] - mtime) > 0.05 or prev[1] != size:
                _FILE_SNAPSHOT[key] = (mtime, size)
                if not initial:
                    rel = fp.relative_to(adir).as_posix()
                    if rel.startswith(".velum_live/"):
                        if fp.name == "live_preview.glb":
                            _broadcast_event("live_model_updated", _read_live_preview_info(adir))
                        continue
                    kind, is_img = _classify_asset_file(rel)
                    _record_activity(
                        kind,
                        f"Updated {rel} in {aname}",
                        asset_name=aname,
                        asset_dir=adir_str,
                        rel_path=rel,
                        abs_path=key,
                        action="modified",
                        is_image=is_img,
                    )
                    if fp.suffix.lower() in _LIVE_MESH_EXTS:
                        _broadcast_event("live_model_updated", _read_live_preview_info(adir))
                    elif fp.name.startswith("build_") and fp.suffix.lower() == ".py":
                        _schedule_live_preview_rebuild(adir, script=fp)
                    elif fp.suffix.lower() == ".blend" and not fp.name.startswith("tmp_"):
                        _schedule_live_preview_rebuild(adir, blend=fp)
                    changed_any = True

    # Also watch `.qa-out` folders adjacent to roots for live QA renders/reports
    qa_dirs: set[Path] = set()
    for root in _default_scan_roots():
        for cand in (root.parent / ".qa-out", root.parent.parent / ".qa-out", root / ".qa-out", REPO_ROOT / ".qa-out"):
            if cand.is_dir():
                qa_dirs.add(cand.resolve())
    for qdir in qa_dirs:
        for fp, mtime, size in _scan_asset_files(qdir, max_depth=2):
            key = str(fp)
            current_keys.add(key)
            prev = _FILE_SNAPSHOT.get(key)
            if prev is None:
                _FILE_SNAPSHOT[key] = (mtime, size)
                if not initial:
                    rel = fp.relative_to(qdir).as_posix()
                    is_img = fp.suffix.lower() in _IMAGE_EXTS
                    _record_activity(
                        "qa",
                        f"QA output created: {rel}",
                        asset_name=fp.parent.name if fp.parent != qdir else "",
                        asset_dir="",
                        rel_path=f".qa-out/{rel}",
                        abs_path=key,
                        action="created",
                        is_image=is_img,
                    )
                    changed_any = True
            elif abs(prev[0] - mtime) > 0.05 or prev[1] != size:
                _FILE_SNAPSHOT[key] = (mtime, size)
                if not initial:
                    rel = fp.relative_to(qdir).as_posix()
                    is_img = fp.suffix.lower() in _IMAGE_EXTS
                    _record_activity(
                        "qa",
                        f"QA output updated: {rel}",
                        asset_name=fp.parent.name if fp.parent != qdir else "",
                        asset_dir="",
                        rel_path=f".qa-out/{rel}",
                        abs_path=key,
                        action="modified",
                        is_image=is_img,
                    )
                    changed_any = True

    if changed_any:
        _broadcast_event("assets_changed", {"ts": time.time()})
    if not initial:
        _flush_due_live_rebuilds()


def _ensure_live_monitor_started() -> None:
    global _MONITOR_STARTED
    with _MONITOR_LOCK:
        if _MONITOR_STARTED:
            return
        _MONITOR_STARTED = True

    def _loop() -> None:
        try:
            _poll_live_filesystem(initial=True)
        except Exception:
            pass
        while True:
            time.sleep(1.2)
            try:
                _poll_live_filesystem(initial=False)
            except Exception:
                pass

    threading.Thread(target=_loop, name="velum-forge-live-monitor", daemon=True).start()
    _ensure_auto_updater_started()


def _has_running_jobs() -> bool:
    with _JOBS_LOCK:
        return any(j.get("status") == "running" for j in _JOBS.values())


def _run_auto_update_check(trigger: str = "poll") -> dict[str, Any]:
    """Check GitHub `velumix/velum-forge` `main` and automatically pull live updates when safe."""
    with _AUTO_UPDATE_LOCK:
        if _AUTO_UPDATE_STATE["updating_now"]:
            return {"ok": True, "busy": True}
        enabled = bool(_AUTO_UPDATE_STATE["enabled"])
        _AUTO_UPDATE_STATE["updating_now"] = True

    try:
        status = _collect_git_status(check_remote=True)
        now = time.time()
        with _AUTO_UPDATE_LOCK:
            _AUTO_UPDATE_STATE["last_checked_ts"] = now
            _AUTO_UPDATE_STATE["deferred_reason"] = ""

        if not status.get("update_available"):
            _broadcast_event("git_status", status)
            return {"ok": True, "updated": False, "git": status}

        if not enabled:
            _broadcast_event("git_status", status)
            return {"ok": True, "updated": False, "git": status}

        if not status.get("is_git"):
            with _AUTO_UPDATE_LOCK:
                _AUTO_UPDATE_STATE["deferred_reason"] = "Host manages updates for non-git install"
            _broadcast_event("git_status", _collect_git_status(check_remote=False))
            return {"ok": True, "updated": False, "git": status}

        if status.get("dirty"):
            with _AUTO_UPDATE_LOCK:
                _AUTO_UPDATE_STATE["deferred_reason"] = "Local uncommitted changes — pull manually to avoid overwriting edits"
            enriched = _collect_git_status(check_remote=False)
            _broadcast_event("git_status", enriched)
            return {"ok": True, "updated": False, "deferred": "dirty", "git": enriched}

        if _has_running_jobs():
            with _AUTO_UPDATE_LOCK:
                _AUTO_UPDATE_STATE["deferred_reason"] = "Update ready — will auto-apply once running job completes"
            enriched = _collect_git_status(check_remote=False)
            _broadcast_event("git_status", enriched)
            return {"ok": True, "updated": False, "deferred": "running_job", "git": enriched}

        pull_res = _pull_git_update(trigger=trigger)
        if pull_res.get("ok"):
            updated_git = pull_res.get("git") or _collect_git_status(check_remote=False)
            with _AUTO_UPDATE_LOCK:
                _AUTO_UPDATE_STATE["last_updated_ts"] = time.time()
                _AUTO_UPDATE_STATE["last_updated_sha"] = updated_git.get("local_sha", "")
                _AUTO_UPDATE_STATE["last_updated_short"] = updated_git.get("local_short", "")
                _AUTO_UPDATE_STATE["last_updated_subject"] = updated_git.get("local_subject", "")
                _AUTO_UPDATE_STATE["deferred_reason"] = ""
            payload = {
                "ts": time.time(),
                "trigger": trigger,
                "local_short": updated_git.get("local_short", ""),
                "local_subject": updated_git.get("local_subject", ""),
                "changed_files": pull_res.get("changed_files") or [],
                "server_changed": bool(pull_res.get("server_changed", False)),
                "git": _collect_git_status(check_remote=False),
            }
            _broadcast_event("git_updated", payload)
            return {"ok": True, "updated": True, **payload}

        _broadcast_event("git_status", _collect_git_status(check_remote=False))
        return pull_res
    finally:
        with _AUTO_UPDATE_LOCK:
            _AUTO_UPDATE_STATE["updating_now"] = False


def _ensure_auto_updater_started() -> None:
    global _AUTO_UPDATER_STARTED
    if os.environ.get("VELUM_FORGE_DISABLE_BG_UPDATER", "").strip() in ("1", "true", "yes"):
        return
    with _AUTO_UPDATE_LOCK:
        if _AUTO_UPDATER_STARTED:
            return
        _AUTO_UPDATER_STARTED = True

    def _watcher() -> None:
        # Run startup check shortly after boot so live updates populate immediately.
        time.sleep(1.5)
        try:
            _run_auto_update_check(trigger="startup")
        except Exception:
            pass
        while True:
            interval = max(30, int(_AUTO_UPDATE_STATE.get("interval_s") or 120))
            time.sleep(interval)
            try:
                _run_auto_update_check(trigger="live_poll")
            except Exception:
                pass

    threading.Thread(target=_watcher, name="velum-forge-auto-updater", daemon=True).start()


def _detect_active_processes(force: bool = False) -> list[dict[str, Any]]:
    """Detect active Blender, Velum Forge QA/Bake, or AI CLI processes on the host."""
    now = time.time()
    with _PROCESS_CACHE_LOCK:
        if not force and (now - _PROCESS_CACHE["ts"]) < 2.5:
            return list(_PROCESS_CACHE["processes"])

    procs: list[dict[str, Any]] = []
    try:
        if platform.system() == "Windows":
            ps_script = (
                "Get-CimInstance Win32_Process | "
                "Where-Object { $_.Name -match 'blender|python|powershell|pwsh|claude|codex|gemini|node' } | "
                "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"
            )
            cp = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=3.0,
                creationflags=windows_creationflags(),
                check=False,
            )
            raw = (cp.stdout or "").strip()
            if raw:
                items = json.loads(raw)
                if isinstance(items, dict):
                    items = [items]
                my_pid = os.getpid()
                for it in items:
                    pid = int(it.get("ProcessId") or 0)
                    if pid == my_pid:
                        continue
                    name = str(it.get("Name") or "")
                    cmd = str(it.get("CommandLine") or "")
                    cl = cmd.lower()
                    role = None
                    if "blender" in name.lower():
                        if "qa_pipeline" in cl or "qa_check" in cl:
                            role = "Blender QA Render"
                        elif "bake" in cl:
                            role = "Cycles PBR Bake"
                        elif "build_" in cl:
                            role = "Blender 3D Build"
                        else:
                            role = "Blender"
                    elif "velum_forge" in cl and "studio" not in cl:
                        role = "Velum Forge CLI"
                    elif "run_qa.ps1" in cl or "qa_pipeline.py" in cl or "compose_sheet.py" in cl:
                        role = "QA Pipeline"
                    elif any(tok in cl for tok in ("build_", "bake_", "cad_core", "cad_attachments")) and "python" in name.lower():
                        role = "Asset Script"
                    elif name.lower().startswith(("claude", "codex", "gemini")):
                        role = f"AI CLI ({name})"
                    if role:
                        procs.append(
                            {
                                "pid": pid,
                                "name": name,
                                "role": role,
                                "command": cmd[:220],
                            }
                        )
        else:
            cp = subprocess.run(["ps", "-eo", "pid,comm,args"], capture_output=True, text=True, timeout=2.0, check=False)
            my_pid = os.getpid()
            for line in (cp.stdout or "").splitlines()[1:]:
                parts = line.strip().split(None, 2)
                if len(parts) < 3:
                    continue
                try:
                    pid = int(parts[0])
                except ValueError:
                    continue
                if pid == my_pid:
                    continue
                name, cmd = parts[1], parts[2]
                cl = cmd.lower()
                if "blender" in name.lower():
                    procs.append({"pid": pid, "name": name, "role": "Blender", "command": cmd[:220]})
                elif "velum_forge" in cl and "studio" not in cl:
                    procs.append({"pid": pid, "name": name, "role": "Velum Forge CLI", "command": cmd[:220]})
    except Exception:
        pass

    with _PROCESS_CACHE_LOCK:
        _PROCESS_CACHE["ts"] = now
        _PROCESS_CACHE["processes"] = procs
    return procs


def _compute_pipeline_stages(
    asset_dir: Path,
    *,
    has_refs: bool,
    has_ref_intel: bool,
    has_brief: bool,
    has_build: bool,
    has_blend: bool,
    qa_summary: dict[str, Any],
    review_history: dict[str, Any],
    pbr_maps: list[dict[str, Any]],
    report_data: dict[str, Any],
    has_export: bool,
    active_job_title: str | None,
    recent_event_kind: str | None,
) -> dict[str, Any]:
    """Compute the 7-stage Velum Forge pipeline status (Stage 0 -> Stage 6) for an asset."""
    job_l = (active_job_title or "").lower()
    iters = review_history.get("iterations") or []
    rev_status = str(review_history.get("status") or "NOT_STARTED")
    rev_passed = rev_status in ("PASSED", "HARD_PASS_PLATEAU", "HARD_PASS_SESSION_CAP", "APPROVED")

    def _stage(idx: int, code: str, label: str, done: bool, running: bool, detail: str, status_override: str | None = None) -> dict[str, Any]:
        st = status_override or ("running" if running else ("done" if done else "pending"))
        return {"index": idx, "code": code, "label": label, "status": st, "detail": detail}

    s0_run = ("analyze" in job_l or "ref" in job_l and "qa" not in job_l) or recent_event_kind == "ref_analysis"
    s1_run = ("brief" in job_l or "scaffold" in job_l) or recent_event_kind == "spec"
    s2_run = ("generate" in job_l or "build" in job_l) or recent_event_kind in ("code", "mesh")
    s3_run = ("qa" in job_l) or recent_event_kind == "qa"
    s4_run = ("review" in job_l or "critic" in job_l) or recent_event_kind == "review"
    s5_run = ("bake" in job_l or "retexture" in job_l) or recent_event_kind == "texture"
    s6_run = "export" in job_l or "roblox" in job_l

    qa_done = bool(qa_summary.get("available"))
    qa_pass = bool(qa_summary.get("pass"))
    qa_override = None
    if qa_done and not s3_run:
        qa_override = "done" if qa_pass else "warn"

    stages = [
        _stage(
            0,
            "S0",
            "Ref & Depth/Normal",
            done=has_ref_intel or (has_refs and has_brief),
            running=s0_run,
            detail="Depth/Normal + Part Cards" if has_ref_intel else ("Refs staged" if has_refs else "Optional refs"),
        ),
        _stage(
            1,
            "S1",
            "Brief & Spec",
            done=has_brief,
            running=s1_run,
            detail="Spec & Brief locked" if has_brief else "Pending spec",
        ),
        _stage(
            2,
            "S2",
            "3D Build",
            done=has_blend or has_build,
            running=s2_run,
            detail="Mesh + Script ready" if (has_blend and has_build) else ("Script ready" if has_build else "Pending build"),
        ),
        _stage(
            3,
            "S3",
            "10-View QA",
            done=qa_done,
            running=s3_run,
            detail=(
                f"{'PASS' if qa_pass else 'FAIL'} ({qa_summary.get('errors_count', 0)}E/{qa_summary.get('warnings_count', 0)}W)"
                if qa_done
                else "Not run yet"
            ),
            status_override=qa_override,
        ),
        _stage(
            4,
            "S4",
            "Critic Loop",
            done=rev_passed,
            running=s4_run,
            detail=(
                f"{len(iters)} iter · {review_history.get('latest_rating', '-')}/10 ({rev_status})"
                if iters
                else "Not reviewed"
            ),
            status_override=("done" if rev_passed else ("running" if (s4_run or len(iters) > 0) else "pending")),
        ),
        _stage(
            5,
            "S5",
            "PBR Bake & LODs",
            done=len(pbr_maps) > 0 or bool(report_data),
            running=s5_run,
            detail=f"{len(pbr_maps)} PBR maps" if pbr_maps else "Not baked",
        ),
        _stage(
            6,
            "S6",
            "Export & Verify",
            done=has_export,
            running=s6_run,
            detail="GLB/FBX ready" if has_export else "Pending export",
        ),
    ]

    done_count = sum(1 for s in stages if s["status"] == "done")
    active_stage = next((s for s in stages if s["status"] == "running"), None)
    if active_stage is None:
        active_stage = next((s for s in stages if s["status"] == "warn"), None)
    if active_stage is None:
        active_stage = next((s for s in stages if s["status"] == "pending"), stages[-1])

    return {
        "stages": stages,
        "current_stage_index": active_stage["index"],
        "current_stage_code": active_stage["code"],
        "current_stage_label": active_stage["label"],
        "completion_pct": int(round((done_count / len(stages)) * 100)),
    }


def _collect_git_status(check_remote: bool = False) -> dict[str, Any]:
    """Inspect local `velum-forge` git status and optionally check GitHub `velumix/velum-forge` `main` HEAD (ETag-cached)."""
    with _AUTO_UPDATE_LOCK:
        au = dict(_AUTO_UPDATE_STATE)

    info: dict[str, Any] = {
        "repo": _GITHUB_REPO,
        "repo_dir": str(REPO_ROOT),
        "is_git": (REPO_ROOT / ".git").exists(),
        "branch": "",
        "local_sha": "",
        "local_short": "",
        "local_subject": "",
        "local_date": "",
        "dirty": False,
        "remote_sha": "",
        "remote_short": "",
        "remote_subject": "",
        "remote_date": "",
        "recent_commits": list(_GIT_REMOTE_CACHE.get("recent_commits") or []),
        "update_available": False,
        "auto_update": bool(au["enabled"]),
        "last_checked_ts": au["last_checked_ts"],
        "last_updated_ts": au["last_updated_ts"],
        "last_updated_short": au["last_updated_short"],
        "last_updated_subject": au["last_updated_subject"],
        "deferred_reason": au["deferred_reason"],
        "version": __version__,
        "error": None,
    }
    if info["is_git"]:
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
            info["local_date"] = _git("log", "-1", "--pretty=%ci")
            info["dirty"] = bool(_git("status", "--porcelain"))
        except Exception as exc:
            info["error"] = str(exc)

    now = time.time()
    cached = _GIT_REMOTE_CACHE.get("data")
    if check_remote or (cached and (now - _GIT_REMOTE_CACHE["ts"]) < 300):
        remote_data = cached
        if check_remote or not cached or (now - _GIT_REMOTE_CACHE["ts"]) >= 300:
            try:
                headers = {
                    "User-Agent": "VelumForge-Studio/2.2",
                    "Accept": "application/vnd.github+json",
                }
                if _GIT_REMOTE_CACHE.get("etag"):
                    headers["If-None-Match"] = str(_GIT_REMOTE_CACHE["etag"])
                req = urllib.request.Request(
                    f"https://api.github.com/repos/{_GITHUB_REPO}/commits?sha=main&per_page=5",
                    headers=headers,
                )
                try:
                    with urllib.request.urlopen(req, timeout=6.0) as resp:
                        etag = resp.headers.get("ETag") or ""
                        payload = json.loads(resp.read().decode("utf-8"))
                        if isinstance(payload, list) and payload:
                            head = payload[0]
                            remote_data = {
                                "sha": str(head.get("sha") or ""),
                                "subject": str(((head.get("commit") or {}).get("message") or "").splitlines()[0]),
                                "date": str((((head.get("commit") or {}).get("committer") or {}).get("date")) or ""),
                            }
                            recent_list = [
                                {
                                    "sha": str(c.get("sha") or ""),
                                    "short": str(c.get("sha") or "")[:7],
                                    "subject": str(((c.get("commit") or {}).get("message") or "").splitlines()[0]),
                                    "date": str((((c.get("commit") or {}).get("committer") or {}).get("date")) or ""),
                                }
                                for c in payload[:5]
                            ]
                            _GIT_REMOTE_CACHE["ts"] = now
                            _GIT_REMOTE_CACHE["etag"] = etag
                            _GIT_REMOTE_CACHE["data"] = remote_data
                            _GIT_REMOTE_CACHE["recent_commits"] = recent_list
                            info["recent_commits"] = recent_list
                except urllib.error.HTTPError as http_err:
                    if http_err.code == 304:
                        _GIT_REMOTE_CACHE["ts"] = now
                    else:
                        raise
            except Exception as exc:
                if check_remote:
                    info["error"] = f"GitHub check failed: {exc}"
        if remote_data:
            info["remote_sha"] = remote_data["sha"]
            info["remote_short"] = remote_data["sha"][:7]
            info["remote_subject"] = remote_data["subject"]
            info["remote_date"] = remote_data["date"]
            if info["local_sha"] and remote_data["sha"] and info["local_sha"] != remote_data["sha"]:
                info["update_available"] = True
    return info


def _pull_git_update(*, trigger: str = "manual") -> dict[str, Any]:
    """Fast-forward pull latest `velumix/velum-forge` `main` into `REPO_ROOT`."""
    if not (REPO_ROOT / ".git").exists():
        return {"ok": False, "error": "Velum Forge directory is not a git checkout."}
    try:
        prev_sha = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5.0,
            creationflags=windows_creationflags(),
            check=False,
        ).stdout.strip()
        fetch = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "fetch", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=25.0,
            creationflags=windows_creationflags(),
            check=False,
        )
        if fetch.returncode != 0:
            return {"ok": False, "error": (fetch.stderr or fetch.stdout or "git fetch failed").strip()}
        pull = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "pull", "--ff-only", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=25.0,
            creationflags=windows_creationflags(),
            check=False,
        )
        if pull.returncode != 0:
            return {
                "ok": False,
                "error": (pull.stderr or pull.stdout or "git pull --ff-only failed (local uncommitted changes?)").strip(),
            }
        new_sha = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5.0,
            creationflags=windows_creationflags(),
            check=False,
        ).stdout.strip()
        changed_files: list[str] = []
        if prev_sha and new_sha and prev_sha != new_sha:
            diff_cp = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "diff", "--name-only", f"{prev_sha}..{new_sha}"],
                capture_output=True,
                text=True,
                timeout=8.0,
                creationflags=windows_creationflags(),
                check=False,
            )
            changed_files = [ln.strip() for ln in (diff_cp.stdout or "").splitlines() if ln.strip()]
        server_changed = any(f.endswith(".py") for f in changed_files)

        _GIT_REMOTE_CACHE["ts"] = 0.0
        _GIT_REMOTE_CACHE["etag"] = ""
        status = _collect_git_status(check_remote=True)
        verb = "Auto-updated" if trigger != "manual" else "Pulled latest"
        _record_activity(
            "git",
            f"{verb} Velum Forge from GitHub (@{status.get('local_short')}) — {status.get('local_subject')}",
            action="updated",
        )
        return {
            "ok": True,
            "output": (pull.stdout or "Already up to date.").strip(),
            "changed_files": changed_files,
            "server_changed": server_changed,
            "git": status,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def discover_assets() -> list[dict[str, Any]]:
    """Scan configured asset roots and assemble metadata, references, v2.2 depth/normal/part cards, renders, QA, reviews, PBR & LODs."""
    assets: list[dict[str, Any]] = []
    now = time.time()

    with _JOBS_LOCK:
        running_jobs = [j for j in _JOBS.values() if j.get("status") == "running"]

    with _EVENTS_LOCK:
        recent_evs = [e for e in _ACTIVITY_EVENTS[-40:] if (now - e["ts"]) < 90.0]

    for source_label, rsub in _iter_asset_dirs():
        py_files = sorted(rsub.glob("*.py"))
        blends = sorted(rsub.glob("*.blend"))
        exports = sorted(
            list(rsub.glob("*.glb"))
            + list(rsub.glob("*.gltf"))
            + list(rsub.glob("*.obj"))
            + list(rsub.glob("*.fbx"))
            + list(rsub.glob("exports/*.glb"))
            + list(rsub.glob("exports/*.gltf"))
            + list(rsub.glob("exports/*.obj"))
            + list(rsub.glob("exports/*.fbx"))
            + list(rsub.glob("export/*.glb"))
            + list(rsub.glob("export/*.gltf"))
            + list(rsub.glob("export/*.obj"))
            + list(rsub.glob("lods/*.glb"))
        )
        viewport_models = [
            p for p in exports if p.suffix.lower() in (".glb", ".gltf", ".obj")
        ]
        viewport_models.sort(
            key=lambda p: (
                0 if "lod0" in p.stem.lower() else (1 if p.suffix.lower() == ".glb" else 2),
                p.name.lower(),
            )
        )
        model_exports = [
            {
                "label": p.name,
                "ext": p.suffix.lower().lstrip("."),
                "path": str(p.resolve()),
            }
            for p in viewport_models[:12]
        ]
        spec_file = rsub / "asset_spec.json"
        brief_file = rsub / "asset_brief.json"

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

        brief_data: dict[str, Any] = {}
        if brief_file.is_file():
            try:
                brief_data = json.loads(brief_file.read_text(encoding="utf-8-sig"))
            except Exception:
                pass

        report_data: dict[str, Any] = {}
        rep_file = rsub / "variants_and_lods_report.json"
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

        # v2.2 Session Quota & Plateau Detection
        session_status: dict[str, Any] = {}
        plateau_detected = False
        plateau_detail = ""
        try:
            ss = get_active_session_status(review_history, review_cfg)
            plateau_detected, plateau_detail = detect_iteration_plateau(ss.get("session_iterations") or [])
            session_status = {
                "session_id": ss.get("session_id", 1),
                "start_iteration": ss.get("start_iteration", 1),
                "budget": ss.get("budget", 10),
                "iterations_used": ss.get("iterations_used", 0),
                "iterations_remaining": ss.get("iterations_remaining", 10),
                "max_allowed_iteration": ss.get("max_allowed_iteration", 10),
                "plateau_detected": plateau_detected,
                "plateau_detail": plateau_detail,
            }
        except Exception:
            pass

        # Collect QA errors/warnings/topology hygiene/part diffs for deep inspection
        qa_details: dict[str, Any] = {
            "errors": list((qa_raw or {}).get("errors") or [])[:25],
            "warnings": list((qa_raw or {}).get("warnings") or [])[:25],
            "topology_hygiene": (qa_raw or {}).get("topology_hygiene") or (qa_raw or {}).get("topology_audit") or {},
            "part_diffs_mm": (qa_raw or {}).get("part_diffs_mm") or ((qa_raw or {}).get("reference_audit") or {}).get("part_diffs_mm") or {},
            "report_path": str(qa_file.resolve()) if qa_file and qa_file.is_file() else None,
        }

        # Collect reference images (with perspective vs ortho metadata + cross-ref roles)
        spec_ref_by_name = {
            str(r.get("filename") or Path(r.get("path", "")).name).lower(): r
            for r in (spec_data.get("references") or [])
        }
        ref_images: list[dict[str, Any]] = []
        ref_dir = rsub / "references"
        if ref_dir.is_dir():
            for rf in sorted(ref_dir.iterdir()):
                if rf.is_file() and rf.suffix.lower() in _IMAGE_EXTS:
                    meta = spec_ref_by_name.get(rf.name.lower(), {})
                    proj = meta.get("projection", "perspective")
                    vw = meta.get("view", "hero")
                    tag = "ORTHO" if proj == "ortho_blueprint" else "PERSP"
                    ref_images.append(
                        {
                            "label": f"Ref [{tag}]: {rf.stem}",
                            "filename": rf.name,
                            "path": str(rf.resolve()),
                            "view": vw,
                            "projection": proj,
                            "role": meta.get("role") or "",
                            "camera": meta.get("camera") or {},
                        }
                    )

        # v2.2 Stage 0 Reference Intelligence: Depth/Normal Relief Sheets + Per-Part Feature Cards
        relief_sheets: list[dict[str, str]] = []
        dn_dir = ref_dir / "depth_normal"
        if dn_dir.is_dir():
            for df in sorted(dn_dir.glob("*.png")):
                kind_tag = "Relief Sheet" if df.stem.endswith("_relief_sheet") else ("Normal" if df.stem.endswith("_normal") else "Depth")
                relief_sheets.append({"label": f"{kind_tag}: {df.stem}", "kind": kind_tag.lower(), "path": str(df.resolve())})

        part_cards: list[dict[str, str]] = []
        parts_dir = ref_dir / "parts"
        if parts_dir.is_dir():
            for pf in sorted(parts_dir.rglob("*.png")):
                group = pf.parent.name if pf.parent != parts_dir else "parts"
                part_cards.append(
                    {
                        "label": pf.stem.replace("_card", "").replace("_", " ").title(),
                        "group": group,
                        "path": str(pf.resolve()),
                    }
                )

        cross_ref_reconciliation = (
            brief_data.get("cross_ref_reconciliation")
            or spec_data.get("cross_ref_reconciliation")
            or {}
        )

        # Collect renders, QA sheets, topology sheets, progression sheet & previews
        images: list[dict[str, Any]] = []
        seen_imgs: set[Path] = set()

        def _add_img(label: str, path_obj: Path, category: str = "render") -> None:
            rp = path_obj.resolve()
            if rp not in seen_imgs and rp.is_file():
                seen_imgs.add(rp)
                try:
                    mtime = rp.stat().st_mtime
                except OSError:
                    mtime = 0.0
                images.append({"label": label, "path": str(rp), "category": category, "mtime": mtime})

        prog_sheet = rsub / "reviews" / "iteration_progression.png"
        if prog_sheet.is_file():
            _add_img("Iteration Progression", prog_sheet, "review")

        for img_dir_name in ("renders", "previews"):
            idir = rsub / img_dir_name
            if idir.is_dir():
                for im in sorted(idir.glob("*.png")):
                    if im.stem == "ref_comparison":
                        lbl, cat = "Ref vs Model", "qa"
                    elif im.stem == "iteration_progression":
                        continue
                    elif "topology" in im.stem.lower():
                        lbl, cat = "Topology Clay + Wireframe", "topology"
                    elif im.stem.startswith("refcam_"):
                        lbl, cat = "Matched " + im.stem.replace("_", " ").title(), "qa"
                    elif im.stem.startswith(("qa_", "contact_sheet")):
                        lbl, cat = im.stem.replace("_", " ").title(), "qa"
                    else:
                        lbl, cat = im.stem.replace("_", " ").title(), "render"
                    _add_img(lbl, im, cat)

        # Also pull fresh sheets from sibling `.qa-out/<slug>/` if present
        for qa_cand in (REPO_ROOT / ".qa-out" / rsub.name, rsub.parent / ".qa-out" / rsub.name, rsub / ".qa-out"):
            if qa_cand.is_dir():
                for im in sorted(qa_cand.glob("*.png")):
                    cat = "topology" if "topology" in im.stem.lower() else "qa"
                    lbl = "Topology Clay + Wireframe" if cat == "topology" else ("Ref vs Model" if im.stem == "ref_comparison" else f"QA: {im.stem.replace('_', ' ').title()}")
                    _add_img(lbl, im, cat)

        if not images and (rsub / "preview.png").is_file():
            _add_img("Preview", rsub / "preview.png", "render")

        def _img_rank(item: dict[str, Any]) -> tuple[int, str]:
            lo_l = item["label"].lower()
            if "iteration progression" in lo_l:
                return (0, item["label"])
            if "ref vs model" in lo_l:
                return (1, item["label"])
            if "topology" in lo_l:
                return (2, item["label"])
            if "streetview" in lo_l:
                return (3, item["label"])
            if "lineup" in lo_l or "macro" in lo_l or "showcase" in lo_l:
                return (4, item["label"])
            if "matched refcam" in lo_l:
                return (5, item["label"])
            return (6, item["label"])

        images.sort(key=_img_rank)

        # Latest image by mtime (for Live Watch Viewport!)
        latest_image = max(images, key=lambda x: x.get("mtime", 0.0))["path"] if images else None

        pbr_maps: list[dict[str, str]] = []
        tex_root = rsub / "textures"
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
                if any(k in i["label"].lower() for k in ("iteration progression", "ref vs model", "topology", "streetview", "lineup"))
            ),
            images[0]["path"] if images else (relief_sheets[0]["path"] if relief_sheets else (ref_images[0]["path"] if ref_images else None)),
        )

        # Recent modified files in this asset dir
        scanned_files = _scan_asset_files(rsub, max_depth=3)
        scanned_files.sort(key=lambda t: t[1], reverse=True)
        last_modified_ts = scanned_files[0][1] if scanned_files else 0.0
        if str(rsub) in _ASSET_LAST_TOUCHED:
            last_modified_ts = max(last_modified_ts, _ASSET_LAST_TOUCHED[str(rsub)])
        recent_files = [
            {
                "rel": fp.relative_to(rsub).as_posix(),
                "path": str(fp.resolve()),
                "mtime": mt,
                "size": sz,
                "kind": _classify_asset_file(fp.relative_to(rsub).as_posix())[0],
            }
            for fp, mt, sz in scanned_files[:12]
        ]

        # Detect whether this asset is currently active (live job or touched within last 90s)
        rsub_str = str(rsub)
        matching_job = next(
            (j for j in running_jobs if j.get("asset_dir") == rsub_str or rsub.name in (j.get("title") or "")),
            None,
        )
        matching_ev = next((e for e in reversed(recent_evs) if e.get("asset_dir") == rsub_str or e.get("asset_name") == rsub.name), None)
        is_active_now = (matching_job is not None) or (matching_ev is not None) or ((now - last_modified_ts) < 90.0)

        inferred_kind = spec_data.get("kind") or ("building" if any(k in rsub.name for k in ("cafe", "building", "hotel", "restaurant", "street")) else "prop")
        c_kind = canonical_kind(inferred_kind)
        meth = resolve_methodology(inferred_kind, subcategory=spec_data.get("subcategory") or spec_data.get("ugc_type"), prompt=spec_data.get("prompt") or rsub.name)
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

        pipeline = _compute_pipeline_stages(
            rsub,
            has_refs=len(ref_images) > 0,
            has_ref_intel=len(relief_sheets) > 0 or len(part_cards) > 0,
            has_brief=brief_file.is_file() or spec_file.is_file(),
            has_build=build_script is not None,
            has_blend=main_blend is not None,
            qa_summary=qa_summary,
            review_history=review_history,
            pbr_maps=pbr_maps,
            report_data=report_data,
            has_export=len(exports) > 0,
            active_job_title=(matching_job or {}).get("title"),
            recent_event_kind=(matching_ev or {}).get("kind"),
        )

        assets.append(
            {
                "id": f"{source_label}:{rsub.name}",
                "name": rsub.name,
                "title": spec_data.get("title") or rsub.name.replace("_", " ").title(),
                "kind": inferred_kind,
                "canonical_kind": c_kind,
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
                "dir": rsub_str,
                "build_script": str(build_script.resolve()) if build_script else None,
                "bake_script": str(bake_script.resolve()) if bake_script else None,
                "blend_file": str(main_blend.resolve()) if main_blend else None,
                "model_exports": model_exports,
                "primary_model_export": model_exports[0]["path"] if model_exports else None,
                "live_preview": _read_live_preview_info(
                    rsub,
                    model_exports=model_exports,
                    build_script=build_script,
                    blend_file=main_blend,
                ),
                "has_variants_report": bool(report_data),
                "report": report_data,
                "qa_summary": qa_summary,
                "qa_details": qa_details,
                "review_loop": review_cfg,
                "verification_mode": review_cfg.get("verification_mode") or spec_data.get("verification_mode") or "hybrid",
                "verify_summary": load_verify_summary(rsub),
                "review_history": review_history,
                "session_status": session_status,
                "pipeline": pipeline,
                "is_active_now": is_active_now,
                "last_modified_ts": last_modified_ts,
                "recent_files": recent_files,
                "hero_image": hero_img,
                "latest_image": latest_image or hero_img,
                "images": images,
                "references": ref_images,
                "relief_sheets": relief_sheets,
                "part_cards": part_cards,
                "cross_ref_reconciliation": cross_ref_reconciliation,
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
    """Package exported 3D meshes (.fbx/.glb/.obj) + PBR textures for Roblox Studio import."""
    rsub = asset_dir.resolve()
    if not rsub.is_dir():
        return {"ok": False, "error": f"Asset directory not found: {rsub}"}

    def _load_json_dict(p: Path) -> dict[str, Any]:
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    spec_data = _load_json_dict(rsub / "asset_spec.json")
    qa_data = _load_json_dict(rsub / "qa_report.json")
    slug = str(spec_data.get("slug") or rsub.name)
    title = str(spec_data.get("title") or slug.replace("_", " ").title())

    # Discover candidate 3D meshes (preferring .fbx for Roblox 3D Importer, then .glb/.gltf/.obj)
    ext_rank = {".fbx": 0, ".glb": 1, ".gltf": 2, ".obj": 3}
    mesh_candidates: list[Path] = []
    for search_dir in (rsub / "exports", rsub / "baked", rsub):
        if not search_dir.is_dir():
            continue
        for fp in sorted(search_dir.rglob("*")):
            if fp.is_file() and fp.suffix.lower() in ext_rank:
                if fp not in mesh_candidates:
                    mesh_candidates.append(fp)
    mesh_candidates.sort(key=lambda p: (ext_rank.get(p.suffix.lower(), 9), p.name.lower()))

    if not mesh_candidates:
        return {
            "ok": False,
            "error": (
                f"No exported 3D mesh (.fbx/.glb/.gltf/.obj) found in {rsub}. "
                "Run Bake & Export first so Roblox Studio has a mesh to import."
            ),
        }

    # Discover PBR texture maps (png/jpg/webp matching common PBR channel suffixes)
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
        "emissive",
    )
    textures_found: list[Path] = []
    for search_dir in (rsub / "textures", rsub / "baked", rsub / "exports", rsub):
        if not search_dir.is_dir():
            continue
        for fp in sorted(search_dir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            low = fp.stem.lower()
            if any(tok in low for tok in pbr_tokens) and "qa_" not in low and "contact" not in low:
                if fp not in textures_found:
                    textures_found.append(fp)

    # Compute Roblox stud dimensions (1 meter = 3.5714 studs)
    dims_m: list[float] | None = None
    for key in ("dimensions_m", "dimensions", "bbox_size"):
        raw_d = qa_data.get(key)
        if isinstance(raw_d, (list, tuple)) and len(raw_d) == 3:
            try:
                dims_m = [max(0.05, float(v)) for v in raw_d]
                break
            except (TypeError, ValueError):
                pass
    if dims_m is None and spec_data.get("length_m"):
        try:
            lm = max(0.1, float(spec_data["length_m"]))
            dims_m = [lm, round(lm * 0.45, 3), round(lm * 0.35, 3)]
        except (TypeError, ValueError):
            dims_m = None
    dims_studs = [round(v * 3.5714, 2) for v in dims_m] if dims_m else None

    safe_slug = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in slug).strip("_") or "forge_asset"
    if workspace_dir and workspace_dir.is_dir():
        staged_dir = (workspace_dir / "assets" / "roblox" / safe_slug).resolve()
    else:
        staged_dir = (rsub / "roblox_handoff").resolve()
    staged_dir.mkdir(parents=True, exist_ok=True)

    staged_meshes: list[str] = []
    for mp in mesh_candidates[:6]:
        dst = staged_dir / mp.name
        if mp.resolve() != dst.resolve():
            shutil.copy2(mp, dst)
        staged_meshes.append(str(dst))

    staged_textures: list[str] = []
    tex_out = staged_dir / "textures"
    if textures_found:
        tex_out.mkdir(parents=True, exist_ok=True)
    for tp in textures_found[:24]:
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
        "textures": staged_textures,
        "dimensions_m": dims_m,
        "dimensions_studs": dims_studs,
        "recommended_import": "Roblox Studio -> Avatar/Home -> Import 3D (select primary_mesh)",
        "staged_at": time.time(),
    }
    manifest_path = staged_dir / "roblox_import_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    _record_activity(
        "export",
        f"Staged '{title}' for Roblox Studio ({len(staged_meshes)} mesh, {len(staged_textures)} PBR tex)",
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
    """Run one or more sequential pipeline commands in a background thread with live SSE log streaming & cancellation."""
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
            _broadcast_event("assets_changed", {"ts": time.time()})
            _record_activity("job", f"Completed job: {title}", asset_name=asset_name, asset_dir=asset_dir, action="done")
            with _AUTO_UPDATE_LOCK:
                has_deferred = bool(_AUTO_UPDATE_STATE.get("deferred_reason")) and bool(_AUTO_UPDATE_STATE.get("enabled"))
            if has_deferred and not _has_running_jobs():
                threading.Thread(target=_run_auto_update_check, kwargs={"trigger": "post_job"}, daemon=True).start()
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


def _build_dashboard_payload(check_remote_git: bool = False) -> dict[str, Any]:
    """Assemble the full Mission Control Dashboard snapshot."""
    assets = discover_assets()
    with _JOBS_LOCK:
        all_jobs = [_serialize_job(j, include_logs=False) for j in list(_JOBS.values())[-20:]]
    running_jobs = [j for j in all_jobs if j.get("status") == "running"]
    with _EVENTS_LOCK:
        recent_activity = list(reversed(_ACTIVITY_EVENTS[-60:]))
    with _AGENT_LOCK:
        agent_telemetry = dict(_AGENT_TELEMETRY)
        # Auto-expire stale host telemetry after 120s without heartbeat
        if agent_telemetry.get("active") and (time.time() - float(agent_telemetry.get("updated_at") or 0.0)) > 120.0:
            agent_telemetry["active"] = False
            agent_telemetry["phase"] = "idle"

    active_procs = _detect_active_processes()

    # Pick the live spotlight asset: active_now > running job > most recently modified > first
    sorted_assets = sorted(assets, key=lambda a: (1 if a.get("is_active_now") else 0, a.get("last_modified_ts") or 0.0), reverse=True)
    active_asset = sorted_assets[0] if sorted_assets else None

    qa_available = [a for a in assets if (a.get("qa_summary") or {}).get("available")]
    qa_passed = [a for a in qa_available if (a.get("qa_summary") or {}).get("pass")]
    ratings = [
        float((a.get("review_history") or {}).get("latest_rating"))
        for a in assets
        if (a.get("review_history") or {}).get("latest_rating") is not None
    ]

    return {
        "ok": True,
        "ts": time.time(),
        "version": __version__,
        "kpis": {
            "total_assets": len(assets),
            "active_assets": sum(1 for a in assets if a.get("is_active_now")),
            "qa_tested": len(qa_available),
            "qa_passed": len(qa_passed),
            "qa_pass_rate": int(round((len(qa_passed) / len(qa_available)) * 100)) if qa_available else None,
            "avg_rating": round(sum(ratings) / len(ratings), 1) if ratings else None,
            "best_rating": round(max(ratings), 1) if ratings else None,
            "running_jobs": len(running_jobs),
            "active_processes": len(active_procs),
        },
        "active_asset_id": active_asset["id"] if active_asset else None,
        "active_asset": active_asset,
        "assets": assets,
        "jobs": list(reversed(all_jobs)),
        "active_processes": active_procs,
        "agent_telemetry": agent_telemetry,
        "recent_activity": recent_activity,
        "git": _collect_git_status(check_remote=check_remote_git),
        "workspace_dir": _ACTIVE_WORKSPACE_DIR or os.environ.get("VELUM_WORKSPACE_DIR") or str(REPO_ROOT),
        "scan_roots": [str(r) for r in _default_scan_roots()],
    }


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
        _ensure_live_monitor_started()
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
                    ev_type, payload = client_q.get(timeout=8.0)
                    msg = f"event: {ev_type}\ndata: {json.dumps(payload)}\n\n"
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    hb = json.dumps({"ts": time.time(), "procs": len(_detect_active_processes())})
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

        if route == "/api/dashboard":
            check_remote = (qs.get("remote") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(_build_dashboard_payload(check_remote_git=check_remote))
            return

        if route == "/api/live-activity":
            with _EVENTS_LOCK:
                evs = list(reversed(_ACTIVITY_EVENTS[-80:]))
            with _AGENT_LOCK:
                agent = dict(_AGENT_TELEMETRY)
            with _JOBS_LOCK:
                running = [_serialize_job(j, include_logs=False) for j in _JOBS.values() if j.get("status") == "running"]
            self._send_json(
                {
                    "ok": True,
                    "ts": time.time(),
                    "events": evs,
                    "processes": _detect_active_processes(),
                    "agent_telemetry": agent,
                    "running_jobs": running,
                }
            )
            return

        if route == "/api/git/status":
            check_remote = (qs.get("remote") or ["0"])[0] in ("1", "true", "yes")
            self._send_json({"ok": True, "git": _collect_git_status(check_remote=check_remote)})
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
            self._send_json(load_review_history(ad))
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

        if route == "/api/live-preview":
            ad = (qs.get("asset_dir") or [""])[0]
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            self._send_json({"ok": True, "live_preview": _read_live_preview_info(Path(ad))})
            return

        if route == "/api/verify":
            ad = (qs.get("asset_dir") or [""])[0]
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            p_ad = Path(ad).resolve()
            v_sum = load_verify_summary(p_ad)
            self._send_json(
                {
                    "ok": True,
                    "verify_summary": v_sum,
                    "compact_ticket": format_compact_defect_ticket(v_sum) if v_sum else None,
                    "dinov2": dinov2_status(),
                    "onnx_scorers": local_onnx_scorers_status(),
                }
            )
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

        if route == "/api/agent-telemetry":
            now = time.time()
            with _AGENT_LOCK:
                _AGENT_TELEMETRY.update(
                    {
                        "active": bool(body.get("active", False)),
                        "source": str(body.get("source") or "velum-code-2"),
                        "thread_title": str(body.get("thread_title") or ""),
                        "bot": str(body.get("bot") or ""),
                        "phase": str(body.get("phase") or ("working" if body.get("active") else "idle")),
                        "active_tool": str(body.get("active_tool") or ""),
                        "detail": str(body.get("detail") or ""),
                        "workspace": str(body.get("workspace") or ""),
                        "updated_at": now,
                    }
                )
                snap = dict(_AGENT_TELEMETRY)
            if body.get("workspace"):
                _register_workspace_root(str(body.get("workspace")))
            _broadcast_event("agent_telemetry", snap)
            self._send_json({"ok": True, "agent_telemetry": snap})
            return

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

        if route == "/api/live-preview/build":
            asset_dir_raw = str(body.get("asset_dir") or "").strip()
            if not asset_dir_raw:
                self._send_json({"ok": False, "error": "asset_dir is required"}, status=400)
                return
            script_raw = str(body.get("script") or "").strip()
            blend_raw = str(body.get("blend") or "").strip()
            res = _trigger_live_preview_build(
                Path(asset_dir_raw),
                script=Path(script_raw) if script_raw else None,
                blend=Path(blend_raw) if blend_raw else None,
                reason="manual",
            )
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if route == "/api/live-preview/config":
            with _LIVE_PREVIEW_LOCK:
                if "auto_build" in body:
                    _LIVE_PREVIEW_STATE["auto_build"] = bool(body.get("auto_build"))
                ab = bool(_LIVE_PREVIEW_STATE["auto_build"])
            _broadcast_event("live_preview_config", {"auto_build": ab, "ts": time.time()})
            self._send_json({"ok": True, "auto_build": ab})
            return

        if route == "/api/verify/mode":
            ad = str(body.get("asset_dir") or "").strip()
            mode = normalize_verification_mode(body.get("mode"))
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=400)
                return
            set_review_config(Path(ad), verification_mode=mode)
            _broadcast_event("assets_changed", {"ts": time.time(), "asset_dir": str(Path(ad).resolve())})
            self._send_json({"ok": True, "verification_mode": mode})
            return

        if route == "/api/verify/run":
            ad = str(body.get("asset_dir") or "").strip()
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=400)
                return
            p_ad = Path(ad).resolve()
            mode = body.get("mode")
            autofix = bool(body.get("autofix", False))
            run_craft = bool(body.get("run_craft", True))
            sync = bool(body.get("sync", False))

            if sync:
                res = run_software_verify(p_ad, mode=mode, autofix=autofix, run_craft=run_craft)
                _broadcast_event("verify_updated", res)
                self._send_json(res, status=200 if res.get("ok") else 400)
                return

            def _run_bg() -> None:
                res = run_software_verify(p_ad, mode=mode, autofix=autofix, run_craft=run_craft)
                if res.get("ok"):
                    _record_activity(
                        "qa",
                        f"Software Verify ({res.get('verification_mode')}): {p_ad.name} scored {res.get('software_score')}/10 ({len(res.get('top_defects') or [])} defect(s))",
                        asset_name=p_ad.name,
                        asset_dir=str(p_ad),
                        action="software_verify",
                    )
                _broadcast_event("verify_updated", res)
                _broadcast_event("assets_changed", {"ts": time.time(), "asset_dir": str(p_ad)})

            threading.Thread(target=_run_bg, name=f"velum-verify-{p_ad.name}", daemon=True).start()
            self._send_json({"ok": True, "running": True, "asset_dir": str(p_ad)})
            return

        if route == "/api/autofit/run":
            ad = str(body.get("asset_dir") or "").strip()
            if not ad or not Path(ad).is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=400)
                return
            p_ad = Path(ad).resolve()
            max_evals = max(4, min(120, int(body.get("max_evals") or 32)))
            apply_flag = bool(body.get("apply", True))
            sync = bool(body.get("sync", False))
            if sync:
                res = run_zero_token_autofit(p_ad, max_evals=max_evals, apply=apply_flag)
                _broadcast_event("autofit_updated", res)
                self._send_json(res, status=200 if res.get("ok") else 400)
                return

            def _fit_bg() -> None:
                res = run_zero_token_autofit(p_ad, max_evals=max_evals, apply=apply_flag)
                if res.get("ok"):
                    _record_activity(
                        "mesh",
                        f"Auto-Fit (0 tok): {p_ad.name} IoU {res['initial']['iou']:.3f} -> {res['final']['iou']:.3f} ({res['evaluations']} evals)",
                        asset_name=p_ad.name,
                        asset_dir=str(p_ad),
                        action="autofit",
                    )
                _broadcast_event("autofit_updated", res)
                _broadcast_event("assets_changed", {"ts": time.time(), "asset_dir": str(p_ad)})

            threading.Thread(target=_fit_bg, name=f"velum-autofit-{p_ad.name}", daemon=True).start()
            self._send_json({"ok": True, "running": True, "asset_dir": str(p_ad)})
            return

        if route == "/api/verify/install-onnx":
            res = install_onnx_runtime()
            self._send_json(res, status=200 if res.get("ok") else 500)
            return

        if route == "/api/jobs/cancel":
            jid = str(body.get("id") or "").strip()
            res = _cancel_job(jid)
            self._send_json(res, status=200 if res.get("ok") else 404)
            return

        if route == "/api/git/config":
            with _AUTO_UPDATE_LOCK:
                if "auto_update" in body:
                    _AUTO_UPDATE_STATE["enabled"] = bool(body.get("auto_update"))
                if body.get("interval_s") is not None:
                    try:
                        _AUTO_UPDATE_STATE["interval_s"] = max(30, min(3600, int(body["interval_s"])))
                    except (TypeError, ValueError):
                        pass
                enabled_now = bool(_AUTO_UPDATE_STATE["enabled"])
            if bool(body.get("check_now", False)) or enabled_now:
                res = _run_auto_update_check(trigger="config")
                self._send_json({"ok": True, "auto_update": enabled_now, "git": res.get("git") or _collect_git_status(check_remote=False), "updated": bool(res.get("updated"))})
                return
            st = _collect_git_status(check_remote=False)
            _broadcast_event("git_status", st)
            self._send_json({"ok": True, "auto_update": enabled_now, "git": st})
            return

        if route == "/api/git/update":
            res = _pull_git_update(trigger="manual")
            if res.get("ok"):
                _broadcast_event(
                    "git_updated",
                    {
                        "ts": time.time(),
                        "trigger": "manual",
                        "local_short": (res.get("git") or {}).get("local_short", ""),
                        "local_subject": (res.get("git") or {}).get("local_subject", ""),
                        "changed_files": res.get("changed_files") or [],
                        "server_changed": bool(res.get("server_changed", False)),
                        "git": res.get("git"),
                    },
                )
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if route == "/api/review/new-session":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            budget_raw = body.get("budget")
            budget = int(budget_raw) if budget_raw not in (None, "") else 10
            reason = str(body.get("reason") or "user_modification").strip()
            status = start_new_review_session(target_dir, budget=budget, reason=reason)
            _record_activity(
                "review",
                f"Started Review Session #{status.get('session_id')} (+{status.get('budget')} iterations) for {target_dir.name}",
                asset_name=target_dir.name,
                asset_dir=str(target_dir),
                action="created",
            )
            _broadcast_event("assets_changed", {"ts": time.time()})
            self._send_json(
                {
                    "ok": True,
                    "session": status,
                    "history": load_review_history(target_dir),
                    "next_iteration_prompt": build_next_iteration_prompt(target_dir),
                }
            )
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
            _record_activity(
                "spec",
                f"Staged asset '{title}' ({c_kind}/{meth.subcategory})",
                asset_name=slug,
                asset_dir=str(asset_dir),
                action="created",
            )
            _broadcast_event("assets_changed", {"ts": time.time()})

            if engine in ("handoff", "velum_agent"):
                self._send_json(
                    {
                        "ok": True,
                        "mode": engine,
                        "slug": slug,
                        "asset_dir": str(asset_dir),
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
                            "error": f"AI CLI '{engine}' was not detected on this PC. Use 'Send to Velum Code Agent', 'Instant Parametric Generator', or copy the AI Handoff Prompt!",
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
                        asset_dir=str(asset_dir),
                        asset_name=slug,
                    )
                    self._send_json({"ok": True, "mode": "job", "job_id": job_id, "slug": slug, "created": created, "handoff_prompt": handoff})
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
                asset_dir=str(asset_dir),
                asset_name=slug,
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
            _broadcast_event("assets_changed", {"ts": time.time()})
            self._send_json({"ok": True, "added": added, "handoff_prompt": build_agent_handoff_prompt(target_dir)})
            return

        if route == "/api/review/config":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            cfg = set_review_config(
                target_dir,
                enabled=body.get("enabled"),
                target_score=body.get("target_score"),
                max_iterations=body.get("max_iterations"),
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
            _broadcast_event("assets_changed", {"ts": time.time()})
            self._send_json(
                {
                    "ok": True,
                    "config": cfg,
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

        if route == "/api/review/snapshot":
            target_dir = Path(str(body.get("asset_dir") or "")).resolve()
            if not target_dir.is_dir():
                self._send_json({"ok": False, "error": "Asset directory not found"}, status=404)
                return
            snap = snapshot_iteration_renders(target_dir, iteration=body.get("iteration"))
            _broadcast_event("assets_changed", {"ts": time.time()})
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
            _record_activity(
                "review",
                f"Logged Iteration {entry.get('iteration')} ({entry.get('honest_rating')}/10) for {target_dir.name}",
                asset_name=target_dir.name,
                asset_dir=str(target_dir),
                action="created",
            )
            _broadcast_event("assets_changed", {"ts": time.time()})
            self._send_json(
                {
                    "ok": True,
                    "entry": entry,
                    "history": load_review_history(target_dir),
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
            kind_arg = body.get("kind")
            use_nb = bool(body.get("use_nanobanana", False))
            gen_turn = bool(body.get("generate_turnaround", False))
            if bool(body.get("async", False)):
                py = find_venv_python()
                cmd = [py, "-m", "velum_forge.cli", "analyze-ref", str(target_dir)]
                if kind_arg:
                    cmd.extend(["--kind", str(kind_arg)])
                if use_nb:
                    cmd.append("--nanobanana")
                if gen_turn:
                    cmd.append("--turnaround")
                jid = _start_chained_job(
                    f"Stage 0 Ref Analyzer ({target_dir.name})",
                    [("Synthesize Depth/Normal Maps & Per-Part Feature Cards", cmd, str(REPO_ROOT))],
                    asset_dir=str(target_dir),
                    asset_name=target_dir.name,
                )
                self._send_json({"ok": True, "job_id": jid})
                return
            summary = analyze_references_dir(
                target_dir,
                kind=kind_arg,
                use_nanobanana=use_nb,
                generate_turnaround=gen_turn,
            )
            if (target_dir / "asset_spec.json").is_file():
                updated = [
                    analyze_reference_image(Path(item["source"]))
                    for item in summary.get("references") or []
                    if item.get("source") and Path(item["source"]).is_file()
                ]
                if updated:
                    sync_references_into_spec(target_dir, updated)
            _broadcast_event("assets_changed", {"ts": time.time()})
            self._send_json({"ok": True, "analysis": summary})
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
            _broadcast_event("assets_changed", {"ts": time.time()})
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
            _broadcast_event("assets_changed", {"ts": time.time()})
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
            p_obj = Path(asset_path).resolve()
            ad = p_obj if p_obj.is_dir() else p_obj.parent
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
                f"10-View QA + Multi-Ref Comparison ({p_obj.name})",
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
                asset_dir=str(ad),
                asset_name=ad.name,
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
            ad = Path(bake_path).resolve().parent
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
                f"{step_lbl} — {ad.name}",
                [
                    (
                        step_lbl,
                        build_safe_blender_bake_cmd(blender_exe, bake_path, threads=threads, user_addons=user_addons),
                        str(ad),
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
                asset_dir=str(ad),
                asset_name=ad.name,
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
    _ensure_live_monitor_started()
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
    print(f"[Velum Forge Studio] Running at {url} (Ctrl+C to stop)", flush=True)
    if open_window:
        threading.Timer(0.45, _open_native_app_window, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[Velum Forge Studio] Shutting down.")
        srv.server_close()
