"""Optional local ONNX perceptual & depth scorers + 2D-to-3D Object-ID Attribution (0 LLM tokens).

Supports two lightweight local ONNX models (no PyTorch required, runs on CPU / DirectML / CUDA):
1. `dinov2_vits14.onnx` (~85 MB): Global [CLS] structural cosine similarity + 16x16 dense patch error map
2. `depth_anything_v2_vits.onnx` (~95 MB): Scale-invariant monocular depth L1 & gradient error (catches
   flat extruded "cardboard" silhouettes that fool 2D silhouette IoU!)

Also provides `attribute_error_map_to_parts(...)` to intersect ANY 2D error heatmap with a 10ms Blender
flat Object-ID render buffer, naming the exact 3D Blender object responsible for each visual defect.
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
_SESSION_CACHE: dict[str, Any] = {}


def _find_onnx_model(env_var: str, filename: str) -> Path | None:
    candidates: list[Path] = []
    env_p = os.environ.get(env_var, "").strip()
    if env_p:
        candidates.append(Path(env_p).expanduser())
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(Path(local_app) / "Velum Code GPUI" / "models" / filename)
        candidates.append(Path(local_app) / "VelumForge" / "models" / filename)
    candidates.append(REPO_ROOT / "models" / filename)
    candidates.append(Path.home() / ".velum-forge" / "models" / filename)
    for c in candidates:
        if c.is_file() and c.stat().st_size > 1024:
            return c.resolve()
    return None


def find_dinov2_onnx_model() -> Path | None:
    """Locate local `dinov2_vits14.onnx` weights if installed."""
    return _find_onnx_model("VELUM_DINOV2_ONNX", "dinov2_vits14.onnx")


def find_depth_anything_v2_onnx() -> Path | None:
    """Locate local `depth_anything_v2_vits.onnx` weights if installed."""
    return _find_onnx_model("VELUM_DEPTH_V2_ONNX", "depth_anything_v2_vits.onnx")


def depth_anything_v2_status() -> dict[str, Any]:
    """Check whether local zero-token ONNX Depth Anything V2 scoring is ready."""
    try:
        import onnxruntime as ort  # type: ignore

        providers = list(ort.get_available_providers())
        ort_ok = True
    except Exception:
        providers = []
        ort_ok = False
    model_path = find_depth_anything_v2_onnx()
    return {
        "available": bool(ort_ok and model_path is not None),
        "onnxruntime_installed": ort_ok,
        "providers": providers,
        "model_path": str(model_path) if model_path else None,
    }


def local_onnx_scorers_status() -> dict[str, Any]:
    """Combined status for all local zero-token ONNX perceptual/depth scorers."""
    d2 = dinov2_status()
    da = depth_anything_v2_status()
    return {
        "onnxruntime_installed": bool(d2["onnxruntime_installed"] or da["onnxruntime_installed"]),
        "dinov2": d2,
        "depth_anything_v2": da,
    }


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


def _preprocess_img(image_path: Path, size: int = 224) -> np.ndarray:
    with Image.open(image_path) as im:
        rgb = im.convert("RGB").resize((size, size), Image.Resampling.BICUBIC)
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
    chw = np.transpose(arr, (2, 0, 1))[None, ...]
    return (chw - _IMAGENET_MEAN) / _IMAGENET_STD


def _preprocess_224(image_path: Path) -> np.ndarray:
    return _preprocess_img(image_path, 224)


def _get_session(model_path: Path) -> Any:
    import onnxruntime as ort  # type: ignore

    p_str = str(model_path)
    cached = _SESSION_CACHE.get(p_str)
    if cached is not None:
        return cached
    avail = ort.get_available_providers()
    preferred = [
        p
        for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider")
        if p in avail
    ] or ["CPUExecutionProvider"]
    sess = ort.InferenceSession(p_str, providers=preferred)
    _SESSION_CACHE[p_str] = sess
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


def compare_render_to_ref_depth_v2(render_path: Path, ref_path: Path) -> dict[str, Any]:
    """Compare rendered 3D model relief vs reference photo using local Depth Anything V2 ONNX."""
    st = depth_anything_v2_status()
    if not st["available"] or not st["model_path"]:
        return {
            "available": False,
            "reason": "Install onnxruntime + depth_anything_v2_vits.onnx for local Depth V2 scoring.",
        }
    if not render_path.is_file() or not ref_path.is_file():
        return {"available": False, "reason": "Missing render or reference image."}

    try:
        sess = _get_session(Path(st["model_path"]))
        inp = sess.get_inputs()[0]
        in_h = inp.shape[2] if isinstance(inp.shape[2], int) and inp.shape[2] > 0 else 518
        d_ren = np.squeeze(sess.run(None, {inp.name: _preprocess_img(render_path, in_h)})[0]).astype(np.float32)
        d_ref = np.squeeze(sess.run(None, {inp.name: _preprocess_img(ref_path, in_h)})[0]).astype(np.float32)

        # Scale- & shift-invariant depth normalization (robust to camera distance / focal offset)
        def _norm_depth(d: np.ndarray) -> np.ndarray:
            lo, hi = float(np.percentile(d, 5)), float(np.percentile(d, 95))
            return np.clip((d - lo) / max(hi - lo, 1e-6), 0.0, 1.0)

        nr = _norm_depth(d_ren)
        nf = _norm_depth(d_ref)
        err_map = np.abs(nr - nf)
        depth_l1 = float(np.mean(err_map))
        grad_r = np.abs(np.diff(nr, axis=1)).mean() + np.abs(np.diff(nr, axis=0)).mean()
        grad_f = np.abs(np.diff(nf, axis=1)).mean() + np.abs(np.diff(nf, axis=0)).mean()
        relief_ratio = float(grad_r / max(grad_f, 1e-5))
        return {
            "available": True,
            "depth_l1": round(depth_l1, 4),
            "relief_ratio": round(relief_ratio, 3),
            "flat_extrusion_warning": bool(relief_ratio < 0.55),
            "provider": sess.get_providers()[0] if sess.get_providers() else "CPU",
        }
    except Exception as exc:
        return {"available": False, "reason": f"Depth Anything V2 ONNX error: {exc}"}


def attribute_error_map_to_parts(
    error_grid: np.ndarray,
    object_id_rgba: np.ndarray,
    id_to_name: dict[str, str],
    *,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Map a 2D error heatmap `(H, W)` directly to exact Blender object names via flat Object-ID RGBA buffer."""
    if error_grid.ndim != 2 or object_id_rgba.ndim != 3 or object_id_rgba.shape[2] < 3:
        return []
    eh, ew = error_grid.shape
    ih, iw = object_id_rgba.shape[:2]
    if (eh, ew) != (ih, iw):
        # Resize error grid cleanly to match Object-ID pass resolution
        e_min, e_max = float(error_grid.min()), float(error_grid.max())
        span = max(e_max - e_min, 1e-6)
        u8 = np.clip(((error_grid - e_min) / span) * 255.0, 0, 255).astype(np.uint8)
        resized = np.asarray(Image.fromarray(u8, mode="L").resize((iw, ih), Image.Resampling.BILINEAR), dtype=np.float32)
        err = (resized / 255.0) * span + e_min
    else:
        err = error_grid.astype(np.float32)

    rgb = object_id_rgba[..., :3].astype(np.int32)
    alpha = object_id_rgba[..., 3] if object_id_rgba.shape[2] >= 4 else np.full((ih, iw), 255, dtype=np.uint8)
    ids = rgb[..., 0] + (rgb[..., 1] << 8) + (rgb[..., 2] << 16)
    valid = (alpha > 127) & (ids > 0)
    if not np.any(valid):
        return []

    results: list[dict[str, Any]] = []
    for obj_id in np.unique(ids[valid]):
        name = id_to_name.get(str(int(obj_id)))
        if not name:
            continue
        mask = valid & (ids == obj_id)
        px_count = int(mask.sum())
        if px_count < 8:
            continue
        mean_err = float(err[mask].mean())
        peak_err = float(np.percentile(err[mask], 90))
        results.append(
            {
                "part": name,
                "mean_error": round(mean_err, 4),
                "peak_error": round(peak_err, 4),
                "pixels": px_count,
            }
        )
    results.sort(key=lambda r: (-r["mean_error"], -r["peak_error"]))
    return results[: max(1, top_k)]

