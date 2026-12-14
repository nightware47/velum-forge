"""Zero-Token Parametric Proportion Auto-Fitter (`velum_forge.autofit`).

Replaces 5-8 manual LLM proportion-nudging turns with a pure-NumPy bounded
Hooke-Jeeves / Adaptive Coordinate Pattern optimizer evaluated directly against
reference silhouette masks (IoU + slice profile error + boundary Chamfer distance)
at 0 LLM tokens.

Reads tunable numeric variables from either:
- `asset_spec.json["tunable_params"]` (`{"param": {"value": v, "min": lo, "max": hi}}` or `[v, lo, hi]`)
- `VF_TUNABLE_PARAMS = {...}` literal dict in `*_dims.py`, `scene_config.py`, or `build_*.py`.
"""
from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from . import REPO_ROOT
from .bake_guard import windows_creationflags
from .brief import segment_foreground_mask
from .doctor import find_blender_exe


def _normalize_mask_128(mask: np.ndarray) -> np.ndarray:
    """Crop tight foreground bounding box and fit centered into a 128x128 binary boolean mask."""
    ys, xs = np.where(mask)
    if ys.size < 4:
        return np.zeros((128, 128), dtype=bool)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = (mask[y0:y1, x0:x1].astype(np.uint8)) * 255
    im = Image.fromarray(crop, mode="L")
    im.thumbnail((116, 116), Image.Resampling.NEAREST)
    canvas = Image.new("L", (128, 128), 0)
    ox = (128 - im.width) // 2
    oy = (128 - im.height) // 2
    canvas.paste(im, (ox, oy))
    return np.asarray(canvas, dtype=np.uint8) > 127


def _boundary_points(mask: np.ndarray) -> np.ndarray:
    """Extract `(N, 2)` normalized `[0, 1]` coordinates of silhouette boundary pixels."""
    if not np.any(mask):
        return np.zeros((0, 2), dtype=np.float32)
    padded = np.pad(mask, 1, mode="constant", constant_values=False)
    eroded = (
        padded[1:-1, 1:-1]
        & padded[:-2, 1:-1]
        & padded[2:, 1:-1]
        & padded[1:-1, :-2]
        & padded[1:-1, 2:]
    )
    edge = mask & (~eroded)
    ys, xs = np.where(edge)
    if ys.size == 0:
        return np.zeros((0, 2), dtype=np.float32)
    # Subsample up to 240 boundary points evenly for sub-millisecond Chamfer calculation
    if ys.size > 240:
        idx = np.linspace(0, ys.size - 1, 240, dtype=int)
        ys, xs = ys[idx], xs[idx]
    h, w = mask.shape
    return np.stack([xs / max(1.0, float(w)), ys / max(1.0, float(h))], axis=1).astype(np.float32)


def compute_silhouette_loss(pred_mask: np.ndarray, target_mask: np.ndarray) -> dict[str, float]:
    """Compute composite silhouette loss = 0.65*(1-IoU) + 0.25*Chamfer + 0.10*SliceErr."""
    pm = _normalize_mask_128(pred_mask)
    tm = _normalize_mask_128(target_mask)

    inter = float(np.logical_and(pm, tm).sum())
    union = float(np.logical_or(pm, tm).sum())
    iou = (inter / union) if union > 0 else 0.0

    # 24-station horizontal + 24-station vertical profile width error
    stations = np.linspace(6, 121, 24, dtype=int)
    h_err = float(np.mean(np.abs(pm[stations, :].mean(axis=1) - tm[stations, :].mean(axis=1))))
    v_err = float(np.mean(np.abs(pm[:, stations].mean(axis=0) - tm[:, stations].mean(axis=0))))
    slice_err = 0.5 * (h_err + v_err)

    # Symmetric boundary Chamfer distance
    bp = _boundary_points(pm)
    bt = _boundary_points(tm)
    if bp.shape[0] > 0 and bt.shape[0] > 0:
        dmat = np.sqrt(np.sum((bp[:, None, :] - bt[None, :, :]) ** 2, axis=2))
        chamfer = 0.5 * (float(dmat.min(axis=1).mean()) + float(dmat.min(axis=0).mean()))
    else:
        chamfer = 1.0

    loss = 0.65 * (1.0 - iou) + 0.25 * min(1.0, chamfer * 4.0) + 0.10 * min(1.0, slice_err * 3.0)
    return {
        "iou": round(iou, 4),
        "chamfer_norm": round(chamfer, 4),
        "slice_err": round(slice_err, 4),
        "loss": round(loss, 5),
    }


def _parse_param_spec(raw_map: dict[str, Any]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for k, v in (raw_map or {}).items():
        name = str(k).strip()
        if not name:
            continue
        if isinstance(v, dict) and "value" in v:
            val = float(v["value"])
            lo = float(v.get("min", val * 0.7))
            hi = float(v.get("max", val * 1.3))
        elif isinstance(v, (list, tuple)) and len(v) >= 3:
            val, lo, hi = float(v[0]), float(v[1]), float(v[2])
        elif isinstance(v, (int, float)):
            val = float(v)
            span = max(abs(val) * 0.25, 0.01)
            lo, hi = val - span, val + span
        else:
            continue
        if hi < lo:
            lo, hi = hi, lo
        val = max(lo, min(hi, val))
        out[name] = {"value": val, "min": lo, "max": hi}
    return out


def discover_tunable_params(asset_dir: Path) -> tuple[dict[str, dict[str, float]], Path | None]:
    """Discover tunable parametric constants from `asset_spec.json` or `VF_TUNABLE_PARAMS` in dims scripts."""
    rsub = asset_dir.resolve()
    spec_p = rsub / "asset_spec.json"
    if spec_p.is_file():
        try:
            spec = json.loads(spec_p.read_text(encoding="utf-8-sig"))
            if isinstance(spec.get("tunable_params"), dict) and spec["tunable_params"]:
                parsed = _parse_param_spec(spec["tunable_params"])
                if parsed:
                    return parsed, spec_p
        except Exception:
            pass

    for pat in ("*_dims.py", "scene_config.py", "scene_constants.py", "build_*.py"):
        for fp in sorted(rsub.glob(pat)):
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8", errors="replace"))
                for node in tree.body:
                    if isinstance(node, ast.Assign):
                        for tgt in node.targets:
                            if isinstance(tgt, ast.Name) and tgt.id == "VF_TUNABLE_PARAMS":
                                lit = ast.literal_eval(node.value)
                                if isinstance(lit, dict):
                                    parsed = _parse_param_spec(lit)
                                    if parsed:
                                        return parsed, fp
            except Exception:
                continue
    return {}, None


def coordinate_pattern_optimize(
    eval_fn: Callable[[dict[str, float]], dict[str, float]],
    param_specs: dict[str, dict[str, float]],
    *,
    max_evals: int = 36,
) -> dict[str, Any]:
    """Pure-NumPy bounded Hooke-Jeeves / Coordinate Pattern optimizer (zero LLM tokens, zero SciPy)."""
    names = sorted(param_specs.keys())
    cur = {k: float(param_specs[k]["value"]) for k in names}
    spans = {k: max(1e-6, float(param_specs[k]["max"]) - float(param_specs[k]["min"])) for k in names}
    steps = {k: spans[k] * 0.16 for k in names}

    eval_count = 0
    best_metrics = eval_fn(dict(cur))
    eval_count += 1
    initial_metrics = dict(best_metrics)
    best_params = dict(cur)
    trace: list[dict[str, Any]] = [{"eval": 1, "loss": best_metrics["loss"], "iou": best_metrics["iou"]}]

    while eval_count < max_evals:
        improved_round = False
        prev_best = dict(best_params)
        for name in names:
            if eval_count >= max_evals:
                break
            lo = float(param_specs[name]["min"])
            hi = float(param_specs[name]["max"])
            step = steps[name]
            if step < spans[name] * 0.005:
                continue
            for direction in (1.0, -1.0):
                if eval_count >= max_evals:
                    break
                cand = dict(best_params)
                cand_val = max(lo, min(hi, cand[name] + direction * step))
                if abs(cand_val - best_params[name]) < 1e-9:
                    continue
                cand[name] = cand_val
                m = eval_fn(cand)
                eval_count += 1
                if m["loss"] < best_metrics["loss"] - 1e-5:
                    best_metrics = m
                    best_params = cand
                    improved_round = True
                    trace.append({"eval": eval_count, "param": name, "loss": m["loss"], "iou": m["iou"]})
                    break

        # Pattern acceleration move if round improved
        if improved_round and eval_count < max_evals:
            pattern = {}
            for name in names:
                lo = float(param_specs[name]["min"])
                hi = float(param_specs[name]["max"])
                pattern[name] = max(lo, min(hi, best_params[name] + (best_params[name] - prev_best[name])))
            m_pat = eval_fn(pattern)
            eval_count += 1
            if m_pat["loss"] < best_metrics["loss"] - 1e-5:
                best_metrics = m_pat
                best_params = pattern
                trace.append({"eval": eval_count, "param": "_pattern", "loss": m_pat["loss"], "iou": m_pat["iou"]})
        elif not improved_round:
            # Shrink step sizes
            all_tiny = True
            for name in names:
                steps[name] *= 0.5
                if steps[name] >= spans[name] * 0.005:
                    all_tiny = False
            if all_tiny:
                break

    solved = {k: round(float(v), 5) for k, v in best_params.items()}
    return {
        "initial": initial_metrics,
        "final": best_metrics,
        "iou_gain": round(best_metrics["iou"] - initial_metrics["iou"], 4),
        "loss_reduction": round(initial_metrics["loss"] - best_metrics["loss"], 5),
        "evaluations": eval_count,
        "solved_params": solved,
        "trace": trace[-15:],
    }


def apply_solved_params(asset_dir: Path, solved_params: dict[str, float], source_file: Path | None) -> list[str]:
    """Write optimized parameter values back into `asset_spec.json` and matching `*_dims.py` constants."""
    updated: list[str] = []
    rsub = asset_dir.resolve()
    spec_p = rsub / "asset_spec.json"
    if spec_p.is_file():
        try:
            spec = json.loads(spec_p.read_text(encoding="utf-8-sig"))
            tp = spec.get("tunable_params")
            if isinstance(tp, dict):
                for k, v in solved_params.items():
                    if k in tp:
                        if isinstance(tp[k], dict):
                            tp[k]["value"] = v
                        elif isinstance(tp[k], list) and len(tp[k]) >= 3:
                            tp[k][0] = v
                        else:
                            tp[k] = v
                spec["tunable_params"] = tp
                spec_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")
                updated.append(str(spec_p))
        except Exception:
            pass

    if source_file and source_file.is_file() and source_file.suffix.lower() == ".py":
        try:
            text = source_file.read_text(encoding="utf-8")
            orig = text
            for k, v in solved_params.items():
                text = re.sub(
                    rf"(?m)^(\s*{re.escape(k)}\s*=\s*)[-+]?[0-9]*\.?[0-9]+",
                    rf"\g<1>{v}",
                    text,
                )
            if text != orig:
                source_file.write_text(text, encoding="utf-8")
                updated.append(str(source_file))
        except Exception:
            pass
    return updated


def run_zero_token_autofit(
    asset_dir: str | Path,
    *,
    max_evals: int = 32,
    apply: bool = False,
    custom_evaluator: Callable[[dict[str, float]], dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Run zero-token parametric proportion optimization for `asset_dir`."""
    started = time.time()
    rsub = Path(asset_dir).resolve()
    if not rsub.is_dir():
        return {"ok": False, "error": f"Asset directory not found: {rsub}"}

    param_specs, source_file = discover_tunable_params(rsub)
    if not param_specs:
        return {
            "ok": False,
            "error": (
                "No tunable parameters found. Define `tunable_params` in `asset_spec.json` "
                "or `VF_TUNABLE_PARAMS = {'param': (val, min, max)}` in `*_dims.py` / `build_*.py`."
            ),
        }

    if custom_evaluator is not None:
        result = coordinate_pattern_optimize(custom_evaluator, param_specs, max_evals=max_evals)
    else:
        blender_exe = find_blender_exe()
        if not blender_exe:
            return {"ok": False, "error": "Blender executable not found for headless silhouette evaluation."}
        ref_dir = rsub / "references"
        refs = sorted(p for p in ref_dir.glob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")) if ref_dir.is_dir() else []
        if not refs:
            return {"ok": False, "error": "No reference image in `references/` to fit proportions against."}
        scripts = sorted(rsub.glob("build_*.py"))
        if not scripts:
            return {"ok": False, "error": "No `build_*.py` script found to evaluate."}

        with Image.open(refs[0]) as ref_im:
            pil_ref = ref_im.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
        target_mask = np.asarray(segment_foreground_mask(pil_ref)["mask"], dtype=bool)

        def _blender_eval(params: dict[str, float]) -> dict[str, float]:
            with tempfile.TemporaryDirectory() as td:
                out_png = Path(td) / "sil.png"
                eval_py = Path(td) / "eval_sil.py"
                eval_py.write_text(
                    (
                        "import bpy, os, runpy, sys\n"
                        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                        f"os.chdir({str(rsub)!r})\n"
                        f"if {str(rsub)!r} not in sys.path: sys.path.insert(0, {str(rsub)!r})\n"
                        f"runpy.run_path({str(scripts[0])!r}, run_name='__main__')\n"
                        "scene = bpy.context.scene\n"
                        "scene.render.engine = 'BLENDER_WORKBENCH'\n"
                        "scene.render.resolution_x = 256\n"
                        "scene.render.resolution_y = 256\n"
                        "scene.render.film_transparent = True\n"
                        "scene.render.image_settings.file_format = 'PNG'\n"
                        "scene.render.image_settings.color_mode = 'RGBA'\n"
                        f"scene.render.filepath = {str(out_png)!r}\n"
                        "bpy.ops.object.camera_add(location=(0, -3.5, 0.5), rotation=(1.5708, 0, 0))\n"
                        "cam = bpy.context.active_object\n"
                        "cam.data.type = 'ORTHO'\n"
                        "scene.camera = cam\n"
                        "bpy.ops.object.select_all(action='SELECT')\n"
                        "try:\n"
                        "    bpy.ops.view3d.camera_to_view_selected()\n"
                        "except Exception:\n"
                        "    pass\n"
                        "bpy.ops.render.render(write_still=True)\n"
                    ),
                    encoding="utf-8",
                )
                env = os.environ.copy()
                env["VF_PARAMS_JSON"] = json.dumps(params)
                env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
                proc = subprocess.run(
                    [str(blender_exe), "--background", "--factory-startup", "--python", str(eval_py)],
                    cwd=str(rsub),
                    capture_output=True,
                    text=True,
                    timeout=45,
                    env=env,
                    creationflags=windows_creationflags(),
                )
                if proc.returncode != 0 or not out_png.is_file():
                    return {"iou": 0.0, "chamfer_norm": 1.0, "slice_err": 1.0, "loss": 1.0}
                with Image.open(out_png) as im:
                    rgba = np.asarray(im.convert("RGBA"))
                pred_mask = rgba[..., 3] > 20
                return compute_silhouette_loss(pred_mask, target_mask)

        result = coordinate_pattern_optimize(_blender_eval, param_specs, max_evals=max_evals)

    applied_files = apply_solved_params(rsub, result["solved_params"], source_file) if apply else []
    payload = {
        "ok": True,
        "asset_dir": str(rsub),
        "asset_name": rsub.name,
        "applied_files": applied_files,
        "elapsed_ms": int((time.time() - started) * 1000),
        **result,
    }
    out_p = rsub / ".velum_live" / "autofit_result.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
