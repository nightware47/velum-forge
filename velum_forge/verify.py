"""Software-First 3D Model Verification & Compact Defect Ticket Engine (`velum_forge.verify`).

Replaces expensive per-iteration multi-image LLM vision loops (~15k-40k tokens/iter) with
a 5-layer deterministic + local-vision verification pipeline:
1. Layer 1: Geometric QA (`qa_report.json`) + Hard-Surface Craft Audit (`craft_audit.py`)
2. Layer 2: Optional Deterministic Auto-Repair (`vforge autofix` / `autofix=True`)
3. Layer 3: Quantitative Reference Silhouette/Slice Metrics + Pure-NumPy CIELAB Delta-E
4. Layer 4: Optional Local ONNX DINOv2-Small/14 Perceptual Scorer (0 LLM tokens)
5. Layer 5: Mode Switch (`hybrid` | `software` | `full_critic`) + Compact ~220-token JSON
   Defect Ticket (`verify_summary.json`) + single 1024px Final Sign-Off Card for `hybrid`.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from . import REPO_ROOT
from .bake_guard import windows_creationflags
from .brief import segment_foreground_mask
from .doctor import find_blender_exe
from .glb_audit import audit_glb_geometry
from .pbr_audit import audit_asset_pbr
from .perceptual_onnx import (
    attribute_error_map_to_parts,
    compare_render_to_ref_depth_v2,
    compare_render_to_ref_dinov2,
    dinov2_status,
    local_onnx_scorers_status,
)
from .review import find_latest_qa_report, get_review_config, score_qa_report


VALID_VERIFICATION_MODES: tuple[str, ...] = ("hybrid", "software", "full_critic")
DEFAULT_VERIFICATION_MODE: str = "hybrid"


def normalize_verification_mode(raw: str | None) -> str:
    val = str(raw or "").strip().lower()
    if val in ("software", "software_only", "zero_vision", "local"):
        return "software"
    if val in ("full", "full_critic", "vision", "legacy"):
        return "full_critic"
    return "hybrid"


def _load_json(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def _srgb_to_lab_mean(rgb_0_255: np.ndarray) -> np.ndarray:
    """Convert `(N, 3)` sRGB uint8 pixels to mean CIELAB `[L*, a*, b*]` (D65, pure NumPy)."""
    if rgb_0_255.size == 0:
        return np.array([50.0, 0.0, 0.0], dtype=np.float64)
    c = rgb_0_255.astype(np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    # sRGB to XYZ (D65)
    m = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ],
        dtype=np.float64,
    )
    xyz = lin @ m.T
    xyz_n = xyz / np.array([0.95047, 1.00000, 1.08883], dtype=np.float64)
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0
    f = np.where(xyz_n > eps, np.cbrt(np.maximum(xyz_n, 0.0)), (kappa * xyz_n + 16.0) / 116.0)
    L = 116.0 * f[:, 1] - 16.0
    a = 500.0 * (f[:, 0] - f[:, 1])
    b = 200.0 * (f[:, 1] - f[:, 2])
    return np.array([float(L.mean()), float(a.mean()), float(b.mean())], dtype=np.float64)


def compute_cielab_material_delta_e(render_path: Path, ref_path: Path) -> dict[str, Any]:
    """Measure perceptual CIELAB Delta-E between foreground pixels of a render and a reference photo."""
    if not render_path.is_file() or not ref_path.is_file():
        return {"available": False}
    try:
        with Image.open(render_path) as im_r:
            pil_r = im_r.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
            arr_r = np.asarray(pil_r)
        with Image.open(ref_path) as im_ref:
            pil_ref = im_ref.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
            arr_ref = np.asarray(pil_ref)

        mask_r = np.asarray(segment_foreground_mask(pil_r)["mask"], dtype=bool)
        mask_ref = np.asarray(segment_foreground_mask(pil_ref)["mask"], dtype=bool)
        fg_r = arr_r[mask_r] if int(mask_r.sum()) > 64 else arr_r.reshape(-1, 3)
        fg_ref = arr_ref[mask_ref] if int(mask_ref.sum()) > 64 else arr_ref.reshape(-1, 3)

        lab_r = _srgb_to_lab_mean(fg_r)
        lab_ref = _srgb_to_lab_mean(fg_ref)
        delta_e = float(np.linalg.norm(lab_r - lab_ref))
        dl = float(lab_r[0] - lab_ref[0])
        hint = ""
        if abs(dl) >= 8.0:
            hint = f"render is {'brighter' if dl > 0 else 'darker'} by {abs(dl):.1f} L*"
        return {
            "available": True,
            "delta_e": round(delta_e, 2),
            "delta_l": round(dl, 2),
            "hint": hint,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _find_best_render_and_ref(asset_dir: Path) -> tuple[Path | None, Path | None]:
    skip_tokens = (
        "diagnostic",
        "topology",
        "normal_audit",
        "progression",
        "signoff",
        "evolution_comparison",
        "contact_sheet",
        "qa_contact",
        "arch_audit",
        "lod_comparison",
        "variants_lineup",
        "comparison_sheet",
        "ref_audit_4panel",
        "object_id",
    )
    render_cands: list[Path] = []
    for sub in (asset_dir / "renders", asset_dir / "previews", asset_dir):
        if not sub.is_dir():
            continue
        for pat in ("ref_comparison.png", "*hero*.png", "*front*.png", "*overview*.png", "*side*.png", "*34*.png", "*.png"):
            for p in sorted(sub.glob(pat)):
                low = p.name.lower()
                if any(skip in low for skip in skip_tokens):
                    continue
                if p not in render_cands:
                    render_cands.append(p)
    best_render = render_cands[0] if render_cands else None

    ref_dir = asset_dir / "references"
    best_ref = None
    if ref_dir.is_dir():
        for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
            cands = sorted(ref_dir.glob(ext))
            if cands:
                best_ref = cands[0]
                break
    return best_render, best_ref


def _find_best_glb(asset_dir: Path) -> Path | None:
    live_glb = asset_dir / ".velum_live" / "live_preview.glb"
    if live_glb.is_file():
        return live_glb
    for sub in (asset_dir, asset_dir / "exports", asset_dir / "build"):
        if not sub.is_dir():
            continue
        glbs = sorted(p for p in sub.glob("*.glb") if p.is_file())
        if glbs:
            return glbs[0]
    return None


def _compute_direct_silhouette_iou(render_path: Path | None, ref_path: Path | None) -> float | None:
    if not render_path or not ref_path or not render_path.is_file() or not ref_path.is_file():
        return None
    try:
        with Image.open(render_path) as im_r:
            pil_r = im_r.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
        with Image.open(ref_path) as im_f:
            pil_f = im_f.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR)
        mr = np.asarray(segment_foreground_mask(pil_r)["mask"], dtype=bool)
        mf = np.asarray(segment_foreground_mask(pil_f)["mask"], dtype=bool)
        cov_r = float(mr.mean())
        cov_f = float(mf.mean())
        if not (0.03 <= cov_r <= 0.88 and 0.03 <= cov_f <= 0.88):
            return None
        inter = int(np.logical_and(mr, mf).sum())
        union = int(np.logical_or(mr, mf).sum())
        if union <= 0:
            return None
        return round(inter / union, 4)
    except Exception:
        return None


def compose_hybrid_signoff_card(asset_dir: Path, render_path: Path | None, ref_path: Path | None, summary: dict[str, Any]) -> Path | None:
    """Create ONE compact 1024x576 JPEG final sign-off card (~1k vision tokens max) for Hybrid Eco mode."""
    if render_path is None or not render_path.is_file():
        return None
    out_path = asset_dir / ".velum_live" / "verify_signoff_card.jpg"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGB", (1024, 576), (13, 18, 28))
    draw = ImageDraw.Draw(canvas)

    score = float(summary.get("software_score") or 0.0)
    m = summary.get("metrics") or {}
    header = (
        f"Velum Forge Hybrid Sign-Off | SW Score: {score:.1f}/10 | "
        f"QA Err: {m.get('qa_errors', 0)} | IoU: {m.get('silhouette_iou', 'n/a')} | "
        f"Bevel: {int(round(float(m.get('bevel_coverage', 1.0)) * 100))}%"
    )
    draw.rectangle([(0, 0), (1024, 34)], fill=(20, 29, 44))
    draw.text((14, 10), header, fill=(226, 232, 240))

    def _paste_fit(img_p: Path, box: tuple[int, int, int, int]) -> None:
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        with Image.open(img_p) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((bw, bh), Image.Resampling.LANCZOS)
            ox = x0 + (bw - rgb.width) // 2
            oy = y0 + (bh - rgb.height) // 2
            canvas.paste(rgb, (ox, oy))

    if ref_path and ref_path.is_file():
        draw.text((16, 42), "MODEL RENDER", fill=(56, 189, 248))
        draw.text((524, 42), "REFERENCE", fill=(250, 204, 21))
        _paste_fit(render_path, (12, 62, 504, 564))
        _paste_fit(ref_path, (520, 62, 1012, 564))
    else:
        _paste_fit(render_path, (12, 52, 1012, 564))

    canvas.save(out_path, format="JPEG", quality=82, optimize=True)
    return out_path


def run_blender_craft_audit(
    asset_dir: Path,
    *,
    autofix: bool = False,
    bake_res: int = 2048,
) -> dict[str, Any]:
    """Run Layer 1 craft audit (+ optional Layer 2 autofix) via headless Blender when available."""
    rsub = asset_dir.resolve()
    blender_exe = find_blender_exe()
    if not blender_exe:
        return {"ok": False, "skipped": True, "reason": "Blender executable not detected."}

    blends = sorted(
        b for b in rsub.glob("*.blend")
        if b.is_file() and not b.name.startswith("tmp_") and ".pre_retexture" not in b.name
    )
    scripts = sorted(rsub.glob("build_*.py"))
    if not blends and not scripts:
        return {"ok": False, "skipped": True, "reason": "No .blend or build_*.py found."}

    out_json = rsub / ".velum_live" / "craft_audit.json"
    craft_script = Path(__file__).resolve().parent / "craft_audit.py"
    cmd = [
        str(blender_exe),
        "--background",
        "--factory-startup",
        "--python",
        str(craft_script),
        "--",
        "--asset-dir",
        str(rsub),
        "--out-json",
        str(out_json),
        "--bake-res",
        str(bake_res),
    ]
    if blends:
        cmd.extend(["--blend", str(blends[0].resolve())])
    elif scripts:
        cmd.extend(["--script", str(scripts[0].resolve())])
    if autofix:
        cmd.append("--autofix")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(rsub),
            capture_output=True,
            text=True,
            timeout=150,
            env=env,
            creationflags=windows_creationflags(),
        )
        if out_json.is_file():
            return _load_json(out_json)
        return {"ok": False, "error": (proc.stderr or proc.stdout or f"exit {proc.returncode}")[-600:]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def run_object_id_attribution(
    asset_dir: Path,
    render_path: Path | None,
    ref_path: Path | None,
    *,
    allow_blender: bool = True,
) -> list[dict[str, Any]]:
    """Attribute 2D silhouette/visual error hotspots directly to exact 3D Blender `obj.name` via flat Object-ID pass."""
    if render_path is None or ref_path is None or not render_path.is_file() or not ref_path.is_file():
        return []
    rsub = asset_dir.resolve()
    live_dir = rsub / ".velum_live"
    id_png = live_dir / "object_id.png"
    id_map_p = live_dir / "object_id_map.json"

    if allow_blender and (not id_png.is_file() or not id_map_p.is_file()):
        blender_exe = find_blender_exe()
        blends = sorted(
            b for b in rsub.glob("*.blend")
            if b.is_file() and not b.name.startswith("tmp_") and ".pre_retexture" not in b.name
        )
        if blender_exe and blends:
            pass_script = Path(__file__).resolve().parent / "object_id_pass.py"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            try:
                subprocess.run(
                    [
                        str(blender_exe),
                        "--background",
                        "--factory-startup",
                        "--python",
                        str(pass_script),
                        "--",
                        "--blend",
                        str(blends[0].resolve()),
                        "--out-png",
                        str(id_png),
                        "--out-map",
                        str(id_map_p),
                        "--res",
                        "256",
                    ],
                    cwd=str(rsub),
                    capture_output=True,
                    text=True,
                    timeout=45,
                    env=env,
                    creationflags=windows_creationflags(),
                )
            except Exception:
                pass

    if not id_png.is_file() or not id_map_p.is_file():
        return []
    try:
        id_to_name = _load_json(id_map_p)
        if not id_to_name:
            return []
        with Image.open(id_png) as im_id:
            obj_rgba = np.asarray(im_id.convert("RGBA"))
        h, w = obj_rgba.shape[:2]
        with Image.open(render_path) as im_r:
            pil_r = im_r.convert("RGB").resize((w, h), Image.Resampling.BILINEAR)
            arr_r = np.asarray(pil_r)
        with Image.open(ref_path) as im_f:
            pil_f = im_f.convert("RGB").resize((w, h), Image.Resampling.BILINEAR)
            arr_f = np.asarray(pil_f)
        mask_r = np.asarray(segment_foreground_mask(pil_r)["mask"], dtype=np.float32)
        mask_f = np.asarray(segment_foreground_mask(pil_f)["mask"], dtype=np.float32)
        sil_diff = np.abs(mask_r - mask_f)
        lum_r = (0.299 * arr_r[..., 0] + 0.587 * arr_r[..., 1] + 0.114 * arr_r[..., 2]) / 255.0
        lum_f = (0.299 * arr_f[..., 0] + 0.587 * arr_f[..., 1] + 0.114 * arr_f[..., 2]) / 255.0
        err_grid = (0.70 * sil_diff + 0.30 * np.abs(lum_r - lum_f)).astype(np.float32)
        return attribute_error_map_to_parts(err_grid, obj_rgba, id_to_name, top_k=3)
    except Exception:
        return []


def run_software_verify(
    asset_dir: str | Path,
    *,
    mode: str | None = None,
    autofix: bool = False,
    run_craft: bool = True,
) -> dict[str, Any]:
    """Execute the 5-layer software-first verification pipeline and write `verify_summary.json`."""
    started = time.time()
    rsub = Path(asset_dir).resolve()
    if not rsub.is_dir():
        return {"ok": False, "error": f"Asset directory not found: {rsub}"}

    spec = _load_json(rsub / "asset_spec.json")
    cfg = get_review_config(rsub)
    v_mode = normalize_verification_mode(mode or cfg.get("verification_mode") or spec.get("verification_mode"))
    bake_res = int(spec.get("bake_res") or 2048)

    # Layer 1A: Existing QA report metrics
    qa_path = find_latest_qa_report(rsub)
    qa_raw = _load_json(qa_path) if qa_path else {}
    qa_scored = score_qa_report(qa_raw if qa_raw else None, cfg, asset_spec=spec, asset_dir=rsub)

    # Layer 1B + Layer 2: Hard-surface craft audit (+ optional deterministic autofix)
    craft_path = rsub / ".velum_live" / "craft_audit.json"
    craft: dict[str, Any] = {}
    if run_craft or autofix:
        craft = run_blender_craft_audit(rsub, autofix=autofix, bake_res=bake_res)
    if not craft.get("ok") and craft_path.is_file():
        craft = _load_json(craft_path)

    # Layer 1C: Pure-Python Zero-Dependency GLB 3D Mesh Audit (works with or without Blender!)
    glb_path = _find_best_glb(rsub)
    glb_audit = (
        audit_glb_geometry(glb_path, expected_dims_m=spec.get("dimensions_m"))
        if glb_path
        else {"available": False}
    )

    # Layer 3: Quantitative reference metrics + CIELAB Delta-E + AAA PBR Realism Validator
    best_render, best_ref = _find_best_render_and_ref(rsub)
    color_audit = compute_cielab_material_delta_e(best_render, best_ref) if (best_render and best_ref) else {"available": False}
    pbr = audit_asset_pbr(rsub)

    # Layer 4: Optional local ONNX DINOv2 + Depth Anything V2 perceptual scorers + Object-ID attribution
    dino = compare_render_to_ref_dinov2(best_render, best_ref) if (best_render and best_ref) else {"available": False}
    depth_v2 = compare_render_to_ref_depth_v2(best_render, best_ref) if (best_render and best_ref) else {"available": False}
    attributed_parts = run_object_id_attribution(rsub, best_render, best_ref, allow_blender=run_craft)

    # Synthesize prioritized compact defect ticket (at most 8 actionable items, ~220 tokens total!)
    defects: list[dict[str, Any]] = []

    for err in (qa_scored.get("errors") or [])[:4]:
        defects.append({"severity": "error", "kind": "qa", "detail": str(err)[:180], "fix": "Resolve geometric QA gate error"})

    if craft.get("ok"):
        if float(craft.get("bevel_coverage", 1.0)) < 0.85 and craft.get("unbeveled_parts"):
            top_b = craft["unbeveled_parts"][0]
            defects.append(
                {
                    "severity": "major",
                    "part": top_b["part"],
                    "kind": "bevel",
                    "detail": f"{top_b['razor_edges']} exterior edge(s) >68deg un-beveled (coverage {craft['bevel_coverage']:.0%})",
                    "fix": "Add 1-2mm 2-segment bevel + WeightedNormal modifier",
                }
            )
        if int(craft.get("sliver_tris") or 0) >= 8 and craft.get("sliver_parts"):
            top_s = craft["sliver_parts"][0]
            defects.append(
                {
                    "severity": "major",
                    "part": top_s["part"],
                    "kind": "shading",
                    "detail": f"{top_s['sliver_tris']} sliver triangles (aspect > 18:1)",
                    "fix": "Add supporting edge loops or clean boolean topology",
                }
            )
        if int(craft.get("warped_quads") or 0) >= 6 and craft.get("warped_parts"):
            top_w = craft["warped_parts"][0]
            defects.append(
                {
                    "severity": "minor",
                    "part": top_w["part"],
                    "kind": "planarity",
                    "detail": f"{top_w['warped_quads']} non-planar quads (>3.5deg twist)",
                    "fix": "Flatten panel vertices or triangulate curved transitions",
                }
            )
        if int(craft.get("sharp_unseamed_edges") or 0) >= 10 and craft.get("seam_parts"):
            top_u = craft["seam_parts"][0]
            defects.append(
                {
                    "severity": "minor",
                    "part": top_u["part"],
                    "kind": "uv_seam",
                    "detail": f"{top_u['unseamed_sharp_edges']} sharp edges lack UV seam splits",
                    "fix": "Mark UV seams along hard edges >65deg before normal baking",
                }
            )
        if float(craft.get("texel_density_spread") or 1.0) > 2.2 and craft.get("texel_density_outliers"):
            top_t = craft["texel_density_outliers"][0]
            defects.append(
                {
                    "severity": "minor",
                    "part": top_t["part"],
                    "kind": "texel_density",
                    "detail": f"TD {top_t['texel_density']} px/m vs median {top_t['median']} px/m (spread {craft['texel_density_spread']}x)",
                    "fix": "Normalize UV island scale to match asset median texel density",
                }
            )
        if int(craft.get("curvature_poles") or 0) >= 8 and craft.get("pole_parts"):
            top_p = craft["pole_parts"][0]
            defects.append(
                {
                    "severity": "minor",
                    "part": top_p["part"],
                    "kind": "curvature_poles",
                    "detail": f"{top_p['curvature_poles']} high-valence poles on curved surfaces (pinching risk)",
                    "fix": "Reroute quad edge loops so extraordinary poles sit on flat rest regions",
                }
            )
        if int(craft.get("curvature_spikes") or 0) >= 8 and craft.get("spike_parts"):
            top_sp = craft["spike_parts"][0]
            defects.append(
                {
                    "severity": "minor",
                    "part": top_sp["part"],
                    "kind": "curvature_spike",
                    "detail": f"{top_sp['curvature_spikes']} smooth-shaded edges >52deg (lumpy shading/boolean pinch)",
                    "fix": "Add bevel/support loop or mark sharp + WeightedNormal",
                }
            )

    if glb_audit.get("available") and glb_audit.get("issues"):
        for giss in glb_audit["issues"][:3]:
            defects.append(giss)

    if pbr.get("available") and pbr.get("issues"):
        for piss in pbr["issues"][:3]:
            defects.append(piss)

    ref_iou = qa_scored.get("ref_iou")
    if ref_iou is None and best_render and best_ref:
        ref_iou = _compute_direct_silhouette_iou(best_render, best_ref)
    if ref_iou is not None and float(ref_iou) < 0.86:
        top_part = attributed_parts[0]["part"] if attributed_parts else None
        defects.append(
            {
                "severity": "major",
                **({"part": top_part} if top_part else {}),
                "kind": "silhouette",
                "detail": (
                    f"Reference silhouette IoU is {float(ref_iou):.3f} (target >= 0.860"
                    + (f", highest error on {top_part}" if top_part else "")
                    + ")"
                ),
                "fix": (
                    f"Run `vforge autofit` or adjust `{top_part}` profile using ref_audit mm slice deltas"
                    if top_part
                    else "Run `vforge autofit` or adjust major profile proportions using ref_audit mm slice deltas"
                ),
            }
        )

    if color_audit.get("available") and float(color_audit.get("delta_e") or 0.0) > 14.0:
        defects.append(
            {
                "severity": "minor",
                "kind": "material_color",
                "detail": f"CIELAB Delta-E vs reference is {color_audit['delta_e']} ({color_audit.get('hint') or 'color drift'})",
                "fix": "Tune base color & roughness closer to extracted reference palette",
            }
        )

    if dino.get("available") and float(dino.get("similarity") or 1.0) < 0.82:
        hot = ", ".join(r["region"] for r in (dino.get("worst_regions") or []))
        defects.append(
            {
                "severity": "major",
                "kind": "perceptual_dinov2",
                "detail": f"Local DINOv2 similarity is {dino['similarity']:.3f} (worst: {hot or 'overall'})",
                "fix": f"Refine geometry and proportions in {hot or 'primary silhouette'}",
            }
        )

    if depth_v2.get("available") and (depth_v2.get("flat_extrusion_warning") or float(depth_v2.get("depth_l1") or 0.0) > 0.24):
        defects.append(
            {
                "severity": "major",
                "kind": "depth_relief",
                "detail": f"Depth V2 L1={depth_v2['depth_l1']} relief_ratio={depth_v2['relief_ratio']} (flat extrusion or shallow sculpted depth)",
                "fix": "Deepen 3D cross-section sculpting and recess/protrusion relief",
            }
        )

    # Deterministic 0.0-10.0 software quality score
    score = 10.0
    score -= int(qa_scored.get("errors_count") or 0) * 1.8
    score -= int(qa_scored.get("warnings_count") or 0) * 0.35
    if craft.get("ok"):
        score -= max(0.0, 0.90 - float(craft.get("bevel_coverage", 1.0))) * 4.5
        score -= min(1.5, int(craft.get("sliver_tris") or 0) * 0.03)
        score -= min(1.0, int(craft.get("warped_quads") or 0) * 0.04)
        score -= max(0.0, float(craft.get("texel_density_spread") or 1.0) - 1.8) * 0.4
    if ref_iou is not None and float(ref_iou) < 0.92:
        score -= (0.92 - float(ref_iou)) * 8.0
    if color_audit.get("available") and float(color_audit.get("delta_e") or 0.0) > 10.0:
        score -= min(1.2, (float(color_audit["delta_e"]) - 10.0) * 0.06)
    if dino.get("available") and float(dino.get("similarity") or 1.0) < 0.90:
        score -= (0.90 - float(dino["similarity"])) * 6.0
    if pbr.get("available") and float(pbr.get("score") or 10.0) < 10.0:
        score -= (10.0 - float(pbr["score"])) * 0.45
    if glb_audit.get("available"):
        score -= min(2.0, int(glb_audit.get("degenerate_tris") or 0) * 0.25)
        score -= min(2.0, int(glb_audit.get("non_manifold_edges") or 0) * 0.15)
        score -= min(2.5, len(glb_audit.get("floating_parts") or []) * 1.4)
    if depth_v2.get("available") and depth_v2.get("flat_extrusion_warning"):
        score -= 1.0
    score = round(max(1.0, min(10.0, score)), 2)

    hard_fail = any(d["severity"] == "error" for d in defects) or int(qa_scored.get("errors_count") or 0) > 0
    gate_pass = (not hard_fail) and (score >= 9.0) and (len([d for d in defects if d["severity"] == "major"]) == 0)

    # Decide if LLM vision is needed in this mode (KEY TOKEN-SAVING GATE!)
    if v_mode == "software":
        vision_required = False
        est_tokens_saved = 28000
    elif v_mode == "hybrid":
        vision_required = bool(gate_pass)  # ZERO images while software fails; 1 compact sign-off card once passed!
        est_tokens_saved = 26500 if not gate_pass else 22000
    else:
        vision_required = True
        est_tokens_saved = 0

    metrics = {
        "qa_errors": int(qa_scored.get("errors_count") or 0),
        "qa_warnings": int(qa_scored.get("warnings_count") or 0),
        "total_tris": int(craft.get("total_tris") or qa_scored.get("total_tris") or glb_audit.get("total_tris") or 0),
        "bevel_coverage": craft.get("bevel_coverage"),
        "sliver_tris": craft.get("sliver_tris") if craft.get("ok") else (glb_audit.get("sliver_tris") if glb_audit.get("available") else None),
        "warped_quads": craft.get("warped_quads"),
        "sharp_unseamed_edges": craft.get("sharp_unseamed_edges"),
        "texel_density_spread": craft.get("texel_density_spread"),
        "curvature_poles": craft.get("curvature_poles"),
        "curvature_spikes": craft.get("curvature_spikes"),
        "detail_balance_70_20_10": craft.get("detail_balance_70_20_10"),
        "glb_watertight": glb_audit.get("watertight") if glb_audit.get("available") else None,
        "glb_non_manifold": glb_audit.get("non_manifold_edges") if glb_audit.get("available") else None,
        "glb_degenerate_tris": glb_audit.get("degenerate_tris") if glb_audit.get("available") else None,
        "glb_floating_parts": len(glb_audit.get("floating_parts") or []) if glb_audit.get("available") else None,
        "glb_bbox_m": glb_audit.get("bbox_m") if glb_audit.get("available") else None,
        "pbr_score": pbr.get("score") if pbr.get("available") else None,
        "silhouette_iou": ref_iou,
        "material_delta_e": color_audit.get("delta_e") if color_audit.get("available") else None,
        "dinov2_sim": dino.get("similarity") if dino.get("available") else None,
        "depth_v2_l1": depth_v2.get("depth_l1") if depth_v2.get("available") else None,
    }

    _sev_rank = {"error": 0, "major": 1, "minor": 2}
    defects.sort(key=lambda d: _sev_rank.get(str(d.get("severity") or "minor"), 3))

    summary: dict[str, Any] = {
        "ok": True,
        "asset_dir": str(rsub),
        "asset_name": rsub.name,
        "verification_mode": v_mode,
        "software_score": score,
        "gate_pass": gate_pass,
        "vision_required": vision_required,
        "estimated_tokens_saved": est_tokens_saved,
        "metrics": metrics,
        "glb_audit": glb_audit,
        "pbr_audit": pbr,
        "attributed_parts": attributed_parts,
        "top_defects": defects[:8],
        "repairs_applied": list(craft.get("repairs_applied") or []),
        "dinov2_status": dinov2_status(),
        "onnx_scorers": local_onnx_scorers_status(),
        "signoff_card_path": None,
        "elapsed_ms": int((time.time() - started) * 1000),
        "updated_at": time.time(),
    }

    if v_mode == "hybrid" and gate_pass:
        card = compose_hybrid_signoff_card(rsub, best_render, best_ref, summary)
        if card:
            summary["signoff_card_path"] = str(card.resolve())

    out_path = rsub / ".velum_live" / "verify_summary.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def load_verify_summary(asset_dir: str | Path) -> dict[str, Any] | None:
    p = Path(asset_dir).resolve() / ".velum_live" / "verify_summary.json"
    if not p.is_file():
        return None
    data = _load_json(p)
    return data if data.get("ok") else None


def format_compact_defect_ticket(summary: dict[str, Any]) -> str:
    """Serialize `verify_summary` into a ~220-token machine-actionable JSON ticket for LLMs."""
    compact = {
        "mode": summary.get("verification_mode", "hybrid"),
        "software_score": summary.get("software_score"),
        "gate_pass": summary.get("gate_pass"),
        "vision_required": summary.get("vision_required"),
        "metrics": {k: v for k, v in (summary.get("metrics") or {}).items() if v is not None},
        "top_defects": summary.get("top_defects") or [],
    }
    if summary.get("signoff_card_path") and summary.get("vision_required"):
        compact["signoff_card"] = summary["signoff_card_path"]
    if summary.get("repairs_applied"):
        compact["autofix_applied"] = summary["repairs_applied"]
    return json.dumps(compact, separators=(",", ":"))
