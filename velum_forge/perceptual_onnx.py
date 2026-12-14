"""Optional local ONNX DINOv2-Small/14 perceptual similarity & patch-error verifier (0 LLM tokens).

Gracefully checks for `onnxruntime` and a local `dinov2_vits14.onnx` model file:
- If available: computes global [CLS] cosine similarity (0.0-1.0) AND a spatial patch-error
  quadrant map pinpointing which image regions diverge most from the reference photo.
- If unavailable: returns `{"available": False, ...}` without crashing or requiring PyTorch.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from . import REPO_ROOT


_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 3, 1, 1)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 3, 1, 1)
_SESSION_CACHE: dict[str, Any] = {"path": "", "session": None}


def find_dinov2_onnx_model() -> Path | None:
    """Locate local `dinov2_vits14.onnx` weights if installed."""
    candidates: list[Path] = []
    env_p = os.environ.get("VELUM_DINOV2_ONNX", "").strip()
    if env_p:
        candidates.append(Path(env_p).expanduser())
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(Path(local_app) / "Velum Code GPUI" / "models" / "dinov2_vits14.onnx")
        candidates.append(Path(local_app) / "VelumForge" / "models" / "dinov2_vits14.onnx")
    candidates.append(REPO_ROOT / "models" / "dinov2_vits14.onnx")
    candidates.append(Path.home() / ".velum-forge" / "models" / "dinov2_vits14.onnx")
    for c in candidates:
        if c.is_file() and c.stat().st_size > 1024:
            return c.resolve()
    return None


def dinov2_status() -> dict[str, Any]:
    """Check whether local zero-token ONNX DINOv2 scoring is ready."""
    try:
        import onnxruntime as ort  # type: ignore

        providers = list(ort.get_available_providers())
        ort_ok = True
    except Exception:
        providers = []
        ort_ok = False
    model_path = find_dinov2_onnx_model()
    return {
        "available": bool(ort_ok and model_path is not None),
        "onnxruntime_installed": ort_ok,
        "providers": providers,
        "model_path": str(model_path) if model_path else None,
    }


def _preprocess_224(image_path: Path) -> np.ndarray:
    with Image.open(image_path) as im:
        rgb = im.convert("RGB").resize((224, 224), Image.Resampling.BICUBIC)
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
    chw = np.transpose(arr, (2, 0, 1))[None, ...]
    return (chw - _IMAGENET_MEAN) / _IMAGENET_STD


def _get_session(model_path: Path) -> Any:
    import onnxruntime as ort  # type: ignore

    p_str = str(model_path)
    if _SESSION_CACHE["path"] == p_str and _SESSION_CACHE["session"] is not None:
        return _SESSION_CACHE["session"]
    avail = ort.get_available_providers()
    preferred = [
        p
        for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider")
        if p in avail
    ] or ["CPUExecutionProvider"]
    sess = ort.InferenceSession(p_str, providers=preferred)
    _SESSION_CACHE["path"] = p_str
    _SESSION_CACHE["session"] = sess
    return sess


def compare_render_to_ref_dinov2(render_path: Path, ref_path: Path) -> dict[str, Any]:
    """Compare a rendered view against a reference image using local ONNX DINOv2-Small/14."""
    st = dinov2_status()
    if not st["available"] or not st["model_path"]:
        return {"available": False, "reason": "Install onnxruntime + dinov2_vits14.onnx for local DINOv2 scoring."}
    if not render_path.is_file() or not ref_path.is_file():
        return {"available": False, "reason": "Missing render or reference image."}

    try:
        sess = _get_session(Path(st["model_path"]))
        in_name = sess.get_inputs()[0].name
        out_ren = sess.run(None, {in_name: _preprocess_224(render_path)})[0][0]
        out_ref = sess.run(None, {in_name: _preprocess_224(ref_path)})[0][0]

        # Global [CLS] similarity
        cls_ren = out_ren[0] if out_ren.ndim == 2 else out_ren
        cls_ref = out_ref[0] if out_ref.ndim == 2 else out_ref
        sim = float(
            np.dot(cls_ren, cls_ref)
            / max(float(np.linalg.norm(cls_ren) * np.linalg.norm(cls_ref)), 1e-8)
        )
        sim = max(0.0, min(1.0, sim))

        worst_regions: list[dict[str, Any]] = []
        if out_ren.ndim == 2 and out_ren.shape[0] == 257 and out_ref.shape[0] == 257:
            # 16x16 dense spatial patch cosine distances -> aggregate into 4 quadrants
            p_ren = out_ren[1:]
            p_ref = out_ref[1:]
            p_ren_n = p_ren / np.maximum(np.linalg.norm(p_ren, axis=1, keepdims=True), 1e-8)
            p_ref_n = p_ref / np.maximum(np.linalg.norm(p_ref, axis=1, keepdims=True), 1e-8)
            dist_grid = (1.0 - np.sum(p_ren_n * p_ref_n, axis=1)).reshape(16, 16)
            quads = [
                ("top_left", float(dist_grid[:8, :8].mean())),
                ("top_right", float(dist_grid[:8, 8:].mean())),
                ("bottom_left", float(dist_grid[8:, :8].mean())),
                ("bottom_right", float(dist_grid[8:, 8:].mean())),
            ]
            quads.sort(key=lambda q: -q[1])
            worst_regions = [{"region": q[0], "patch_error": round(q[1], 3)} for q in quads[:2]]

        return {
            "available": True,
            "similarity": round(sim, 4),
            "worst_regions": worst_regions,
            "provider": sess.get_providers()[0] if sess.get_providers() else "CPU",
        }
    except Exception as exc:
        return {"available": False, "reason": f"ONNX DINOv2 inference error: {exc}"}
