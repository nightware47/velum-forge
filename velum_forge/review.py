"""Optional Iterative Visual Critic & Honest Rating Review Engine (`velum_forge.review`).

Provides an opt-in, configurable critique loop for any Velum Forge asset:
- Stores configuration in `<asset_dir>/asset_spec.json` (`review_loop.enabled`: True/False).
- Archives per-iteration renders & `qa_report.json` under `<asset_dir>/reviews/iter_XX/`.
- Records brutally honest 0.0-10.0 ratings, rubric breakdowns, strengths, and categorized defects
  in `<asset_dir>/reviews/review_history.json` + `<asset_dir>/reviews/REVIEW_LOG.md`.
- Enforces objective QA gate caps (e.g. cannot claim >= 9.0/10 while `qa_report.json` has errors).
- Composes `<asset_dir>/reviews/iteration_progression.png` showing visual + rating evolution.
- Generates focused next-iteration critique prompts targeting unresolved defects.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

DEFAULT_RUBRIC_WEIGHTS: dict[str, float] = {
    "silhouette_proportions": 0.15,
    "reference_fidelity": 0.15,
    "prop_craft": 0.20,
    "texture_fidelity": 0.20,
    "detail_craft": 0.10,
    "geometric_qa": 0.10,
    "scene_continuity": 0.10,
}

RUBRIC_LABELS: dict[str, str] = {
    "silhouette_proportions": "Silhouette, Massing & Real-World Scale",
    "reference_fidelity": "Reference Fidelity (Matched Angles & Proportions)",
    "prop_craft": "3D Asset Props & Products (Sculpted Silhouettes — Zero Basic Shapes)",
    "texture_fidelity": "Texture, Label & Bake Fidelity (Printed Packaging, Wall Tiles, Texel Density)",
    "detail_craft": "Secondary Architectural Craft (Hardware, Trim, Doors, Lighting)",
    "geometric_qa": "Geometric QA Gate (Normals, Contacts, UVs, Budgets, Audits)",
    "scene_continuity": "Grounding, Seam Transitions & Interior Window Clearances",
}

RUBRIC_ALIASES: dict[str, str] = {
    "silhouette": "silhouette_proportions",
    "proportions": "silhouette_proportions",
    "reference": "reference_fidelity",
    "props": "prop_craft",
    "prop_geometry": "prop_craft",
    "products": "prop_craft",
    "interior_props": "prop_craft",
    "interior_realism": "prop_craft",
    "materials": "texture_fidelity",
    "materials_lighting": "texture_fidelity",
    "textures": "texture_fidelity",
    "texture_quality": "texture_fidelity",
    "architecture": "detail_craft",
    "detail_consistency": "detail_craft",
    "qa": "geometric_qa",
    "continuity": "scene_continuity",
}

DEFAULT_REVIEW_CONFIG: dict[str, Any] = {
    "enabled": False,
    "target_score": 10.0,
    "max_iterations": 0,
    "require_zero_qa_errors": True,
    "require_zero_qa_warnings": True,
    "strict_ten": True,
    "focus_notes": "",
    "rubric_weights": dict(DEFAULT_RUBRIC_WEIGHTS),
}

# Palette for Pillow visual progression sheet
_BG = (15, 20, 30)
_CARD = (23, 31, 46)
_HEADER = (28, 37, 54)
_BORDER = (52, 65, 88)
_TEXT = (241, 245, 249)
_MUTED = (148, 163, 184)
_GREEN = (34, 197, 94)
_AMBER = (245, 158, 11)
_RED = (239, 68, 68)
_CYAN = (34, 211, 238)
_INK = (11, 18, 32)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _load_json(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}
    return {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def normalize_review_config(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a clean, validated review loop configuration dict (rating target locked at 10.0/10)."""
    cfg = copy.deepcopy(DEFAULT_REVIEW_CONFIG)
    if isinstance(raw, dict):
        if "enabled" in raw:
            cfg["enabled"] = bool(raw["enabled"])
        if "max_iterations" in raw and raw["max_iterations"] is not None:
            cfg["max_iterations"] = max(0, min(50, int(raw["max_iterations"])))
        if "require_zero_qa_errors" in raw:
            cfg["require_zero_qa_errors"] = bool(raw["require_zero_qa_errors"])
        if "require_zero_qa_warnings" in raw:
            cfg["require_zero_qa_warnings"] = bool(raw["require_zero_qa_warnings"])
        if "focus_notes" in raw and raw["focus_notes"] is not None:
            cfg["focus_notes"] = str(raw["focus_notes"]).strip()
        if isinstance(raw.get("rubric_weights"), dict):
            weights = {}
            for k, default_w in DEFAULT_RUBRIC_WEIGHTS.items():
                try:
                    weights[k] = max(0.0, float(raw["rubric_weights"].get(k, default_w)))
                except (TypeError, ValueError):
                    weights[k] = default_w
            total_w = sum(weights.values())
            if total_w > 0:
                cfg["rubric_weights"] = {k: round(v / total_w, 4) for k, v in weights.items()}
    # Strict Always-10/10 rule: never approve or settle for any score below 10.0 / 10
    cfg["target_score"] = 10.0
    cfg["strict_ten"] = True
    return cfg


def get_review_config(asset_dir: str | Path) -> dict[str, Any]:
    """Read `review_loop` configuration from `<asset_dir>/asset_spec.json`."""
    ad = Path(asset_dir).resolve()
    spec = _load_json(ad / "asset_spec.json")
    return normalize_review_config(spec.get("review_loop"))


def set_review_config(
    asset_dir: str | Path,
    *,
    enabled: bool | None = None,
    target_score: float | None = None,
    max_iterations: int | None = None,
    require_zero_qa_errors: bool | None = None,
    require_zero_qa_warnings: bool | None = None,
    strict_ten: bool | None = None,
    focus_notes: str | None = None,
    high_poly_uncapped: bool | None = None,
    allow_web_research: bool | None = None,
    reference_urls: list[str] | str | None = None,
    include_botanics: bool | None = None,
    include_roads: bool | None = None,
    generate_lods: bool | None = None,
    generate_variants: bool | None = None,
    detail_tier: str | None = None,
    detail_overrides: dict[str, Any] | list[str] | str | None = None,
) -> dict[str, Any]:
    """Update and persist `review_loop` (locked 10.0/10 target) & opt-in asset flags in `asset_spec.json`."""
    from .references import DETAIL_TIER_PRESETS, normalize_detail_overrides, normalize_detail_tier

    ad = Path(asset_dir).resolve()
    ad.mkdir(parents=True, exist_ok=True)
    spec_path = ad / "asset_spec.json"
    spec = _load_json(spec_path)
    if not spec:
        slug = ad.name
        spec = {
            "schema": "velum-forge/asset-spec/v2",
            "slug": slug,
            "title": slug.replace("_", " ").title(),
            "kind": "prop",
            "prompt": slug.replace("_", " ").title(),
            "target_length_m": 1.2,
            "qa_profile": "roblox",
            "high_poly_uncapped": False,
            "qa_max_tris": 300000,
            "include_botanics": False,
            "include_roads": False,
            "generate_lods": False,
            "generate_variants": False,
            "variants_count": 1,
            "detail_tier": "standard",
            "detail_overrides": {},
            "detail_tier_preset": dict(DETAIL_TIER_PRESETS["standard"]),
            "allow_web_research": False,
            "reference_urls": [],
            "ortho_blueprint_grid": False,
            "references": [],
        }

    cfg = normalize_review_config(spec.get("review_loop"))
    if enabled is not None:
        cfg["enabled"] = bool(enabled)
    elif strict_ten is True:
        cfg["enabled"] = True
    if max_iterations is not None:
        cfg["max_iterations"] = max(0, min(50, int(max_iterations)))
    if require_zero_qa_errors is not None:
        cfg["require_zero_qa_errors"] = bool(require_zero_qa_errors)
    if require_zero_qa_warnings is not None:
        cfg["require_zero_qa_warnings"] = bool(require_zero_qa_warnings)
    if focus_notes is not None:
        cfg["focus_notes"] = str(focus_notes).strip()

    # Always keep target locked at 10.0 / 10 regardless of caller override
    cfg["target_score"] = 10.0
    cfg["strict_ten"] = True

    if reference_urls is not None:
        import re as _re

        raw_items = _re.split(r"[\r\n,]+", reference_urls) if isinstance(reference_urls, str) else [
            line for item in reference_urls if item is not None for line in _re.split(r"[\r\n]+", str(item))
        ]
        clean_urls: list[str] = []
        seen_u: set[str] = set()
        for it in raw_items:
            u = it.strip()
            if u and u.lower() not in seen_u:
                seen_u.add(u.lower())
                clean_urls.append(u)
        spec["reference_urls"] = clean_urls
        if clean_urls and allow_web_research is None:
            spec["allow_web_research"] = True

    if allow_web_research is not None:
        spec["allow_web_research"] = bool(allow_web_research)

    if include_botanics is not None:
        spec["include_botanics"] = bool(include_botanics)
    else:
        spec.setdefault("include_botanics", False)

    if include_roads is not None:
        spec["include_roads"] = bool(include_roads)
    else:
        spec.setdefault("include_roads", False)

    if generate_lods is not None:
        spec["generate_lods"] = bool(generate_lods)
    else:
        spec.setdefault("generate_lods", False)

    if generate_variants is not None:
        spec["generate_variants"] = bool(generate_variants)
        spec["variants_count"] = 4 if bool(generate_variants) else 1
    else:
        spec.setdefault("generate_variants", False)
        spec.setdefault("variants_count", 4 if spec.get("generate_variants") else 1)

    cur_tier = normalize_detail_tier(spec.get("detail_tier"), high_poly=False)
    if high_poly_uncapped is not None:
        hp = bool(high_poly_uncapped)
        spec["high_poly_uncapped"] = hp
        spec["qa_max_tris"] = 0 if hp else 300000
        if hp:
            spec["qa_profile"] = "game"
            if detail_tier is None and cur_tier == "standard":
                cur_tier = "high"
        elif spec.get("kind") not in ("building", "arch") and spec.get("qa_profile") == "game":
            spec["qa_profile"] = "roblox"

    if detail_tier is not None:
        cur_tier = normalize_detail_tier(detail_tier)

    spec["detail_tier"] = cur_tier
    spec["detail_tier_preset"] = dict(DETAIL_TIER_PRESETS[cur_tier])

    if detail_overrides is not None:
        spec["detail_overrides"] = normalize_detail_overrides(detail_overrides)
    else:
        spec.setdefault("detail_overrides", {})

    # Keep workflow_commands synchronized with active toggles & detail tier
    slug = spec.get("slug") or ad.name
    hp_eff = bool(spec.get("high_poly_uncapped", False))
    qa_prof = str(spec.get("qa_profile") or ("game" if hp_eff else "roblox"))
    qa_cmd = f'vforge qa "{ad / f"build_{slug}.py"}" --profile {qa_prof}'
    if hp_eff:
        qa_cmd += " --high-poly --max-tris 0"
    elif qa_prof == "game":
        qa_cmd += " --max-tris 300000"
    qa_cmd += f" --forward-axis +Y --detail-tier {cur_tier}"
    if spec.get("ortho_blueprint_grid"):
        qa_cmd += " --ortho-grid"
    if cfg["enabled"]:
        qa_cmd += " --snapshot-iteration"

    bake_cmd = f'vforge bake "{ad / "bake_lod_variants.py"}"'
    if spec.get("generate_lods"):
        bake_cmd += " --lods"
    if spec.get("generate_variants"):
        bake_cmd += " --variants"

    wf = dict(spec.get("workflow_commands") or {})
    wf["qa"] = qa_cmd
    wf["bake"] = bake_cmd
    spec["workflow_commands"] = wf

    spec["review_loop"] = cfg
    spec["rate_to_ten"] = bool(cfg["enabled"])
    _write_json(spec_path, spec)
    return cfg


def find_latest_qa_report(asset_dir: str | Path) -> Path | None:
    """Locate the freshest `qa_report.json` for `asset_dir` (in `renders/`, asset root, or `.qa-out/`)."""
    ad = Path(asset_dir).resolve()
    candidates: list[Path] = []
    for p in (ad / "renders" / "qa_report.json", ad / "qa_report.json"):
        if p.is_file():
            candidates.append(p)

    # Search workspace `.qa-out/` matching build script stem or asset folder name
    stems = {ad.name, f"build_{ad.name}"}
    for pyf in ad.glob("build_*.py"):
        stems.add(pyf.stem)

    search_roots = [ad.parent.parent / ".qa-out", ad.parent / ".qa-out"]
    from . import REPO_ROOT

    search_roots.append(REPO_ROOT / ".qa-out")
    for qa_root in search_roots:
        if not qa_root.is_dir():
            continue
        for stem in stems:
            cand = qa_root / stem / "qa_report.json"
            if cand.is_file():
                candidates.append(cand)

    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def _evaluate_reference_fidelity_cap(
    qa: dict[str, Any] | None,
    spec_doc: dict[str, Any] | None,
    *,
    asset_dir: str | Path | None = None,
    renders_inspected: list[str] | None = None,
) -> tuple[float, str, float | None]:
    """Compute quantitative `reference_fidelity` cap & subscore when `asset_spec.json` has references."""
    refs_list = list((spec_doc or {}).get("references") or [])
    if not refs_list:
        return 10.0, "", None

    ref_audit = qa.get("reference_audit") if isinstance(qa, dict) else None
    has_4panel = True
    if isinstance(qa, dict):
        if qa.get("ref_comparison_4panel") is False:
            has_4panel = False
        elif qa.get("ref_comparison_panels") is not None and int(qa["ref_comparison_panels"]) < 4:
            has_4panel = False

    if asset_dir is not None and has_4panel:
        ad = Path(asset_dir)
        cand_paths = [ad / "renders" / "ref_comparison.png", ad / "ref_comparison.png"]
        if isinstance(qa, dict):
            for k in ("ref_comparison_sheet", "ref_comparison"):
                if qa.get(k):
                    cand_paths.append(Path(str(qa[k])))
        for p in renders_inspected or ():
            if str(p).lower().endswith("ref_comparison.png"):
                cand_paths.append(Path(p))
        has_4panel = any(p.is_file() for p in cand_paths)

    if not isinstance(ref_audit, dict) or not ref_audit or not has_4panel:
        missing_parts = []
        if not isinstance(ref_audit, dict) or not ref_audit:
            missing_parts.append("reference_audit in qa_report.json")
        if not has_4panel:
            missing_parts.append("4-panel ref_comparison.png")
        return (
            8.0,
            f"Capped at 8.0/10 because references are present but {' and '.join(missing_parts)} is missing.",
            7.5,
        )

    def _f(val: Any) -> float | None:
        if val is None:
            return None
        if isinstance(val, dict):
            val = val.get("max", val.get("mean"))
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    iou = _f(ref_audit.get("silhouette_iou", ref_audit.get("min_iou")))
    slice10 = _f(ref_audit.get("slice_10_width_err_pct", ref_audit.get("max_slice_10_err_pct")))
    plumb = _f(ref_audit.get("plumb_line_overhang_err_pct", ref_audit.get("max_plumb_err_pct")))
    brief_err = _f(ref_audit.get("brief_ratio_err_pct"))

    kind = str((spec_doc or {}).get("kind") or "").strip().lower()
    subcat = str((spec_doc or {}).get("subcategory") or "").strip().lower()
    slug = str((spec_doc or {}).get("slug") or "").strip().lower()
    has_ortho_ref = any(
        isinstance(r, dict)
        and (
            str(r.get("projection") or "").lower() == "ortho_blueprint"
            or str(r.get("view") or "").startswith("ortho_")
        )
        for r in refs_list
    )
    is_monument = subcat == "civic_monument" or any(k in slug for k in ("monument", "cairn", "statue"))
    seg_mode = str(ref_audit.get("segmentation_mode") or ref_audit.get("mode") or "").strip().lower()
    is_outdoor_arch = (seg_mode == "outdoor_perspective") or (
        kind in ("building", "arch") and not is_monument and not has_ortho_ref
    )

    if is_outdoor_arch:
        if brief_err is not None:
            if brief_err > 8.0:
                return (
                    7.5,
                    f"Capped at 7.5/10 because outdoor perspective brief_ratio_err_pct={brief_err:.1f}% > 8.0%.",
                    7.0,
                )
            if brief_err > 5.0:
                return (
                    9.5,
                    f"Capped at 9.5/10 because outdoor perspective brief_ratio_err_pct={brief_err:.1f}% > 5.0%.",
                    9.0,
                )
        return 10.0, "", 10.0

    # Isolated / product / UGC / monument / ortho reference thresholds
    if (iou is not None and iou < 0.88) or (slice10 is not None and slice10 > 10.0):
        reasons = []
        if iou is not None and iou < 0.88:
            reasons.append(f"silhouette_iou={iou:.3f} < 0.88")
        if slice10 is not None and slice10 > 10.0:
            reasons.append(f"slice_10_width_err_pct={slice10:.1f}% > 10.0%")
        return (
            7.0,
            f"Capped at 7.0/10 due to reference silhouette mismatch ({', '.join(reasons)}).",
            6.5,
        )
    if (
        (iou is not None and iou < 0.93)
        or (slice10 is not None and slice10 > 6.0)
        or (plumb is not None and plumb > 3.0)
    ):
        reasons = []
        if iou is not None and iou < 0.93:
            reasons.append(f"silhouette_iou={iou:.3f} < 0.93")
        if slice10 is not None and slice10 > 6.0:
            reasons.append(f"slice_10_width_err_pct={slice10:.1f}% > 6.0%")
        if plumb is not None and plumb > 3.0:
            reasons.append(f"plumb_line_overhang_err_pct={plumb:.1f}% > 3.0%")
        return (
            9.5,
            f"Capped at 9.5/10 because reference fidelity is below 10/10 gate ({', '.join(reasons)}).",
            9.2,
        )
    return 10.0, "", 10.0


def score_qa_report(
    qa: dict[str, Any] | None,
    cfg: dict[str, Any] | None = None,
    *,
    asset_spec: dict[str, Any] | None = None,
    asset_dir: str | Path | None = None,
    renders_inspected: list[str] | None = None,
) -> dict[str, Any]:
    """Compute an objective 0-10 geometric QA subscore and hard rating cap from `qa_report.json`."""
    c = normalize_review_config(cfg)
    spec_doc = asset_spec if asset_spec is not None else (_load_json(Path(asset_dir) / "asset_spec.json") if asset_dir else None)
    ref_cap, ref_reason, ref_score = _evaluate_reference_fidelity_cap(
        qa, spec_doc, asset_dir=asset_dir, renders_inspected=renders_inspected
    )
    if not qa:
        return {
            "available": False,
            "pass": None,
            "errors_count": 0,
            "warnings_count": 0,
            "total_tris": 0,
            "qa_score": 7.0,
            "ref_score": ref_score,
            "rating_cap": ref_cap,
            "cap_reason": ref_reason,
            "errors": [],
            "warnings": [],
        }

    errors = list(qa.get("errors") or [])
    warnings = list(qa.get("warnings") or [])
    err_n = len(errors)
    warn_n = len(warnings)
    passed = bool(qa.get("pass", err_n == 0)) and err_n == 0

    # Objective geometric QA subscore
    score = 10.0 - err_n * 2.0 - warn_n * 0.45
    score = round(max(1.0, min(10.0, score)), 1)

    rating_cap = 10.0
    cap_reason = ""
    severe_asset_prefixes = (
        "prop-craft-audit:",
        "island-normal-uv-audit:",
        "plumbing-fixture-audit:",
        "shader-mapping-audit:",
    )
    severe_asset_errs = [
        e for e in errors
        if any(p in str(e).strip().lower() for p in severe_asset_prefixes)
    ]
    if err_n > 0 and c["require_zero_qa_errors"]:
        if len(severe_asset_errs) >= 3:
            rating_cap = min(rating_cap, 3.5)
            cap_reason = (
                f"Capped at 3.5/10 because qa_report.json has {len(severe_asset_errs)} severe prop/UV/normal/fixture "
                f"bug error(s) (clipped handles, buried props, inverted normals, collapsed UVs, or sinkless faucets)."
            )
        elif len(severe_asset_errs) >= 1:
            rating_cap = min(rating_cap, 4.9)
            cap_reason = (
                f"Capped at 4.9/10 because qa_report.json has {len(severe_asset_errs)} severe prop/UV/normal/fixture "
                f"bug error(s) — fix every bugged asset before claiming high quality."
            )
        else:
            rating_cap = min(rating_cap, 7.9)
            cap_reason = f"Capped at 7.9/10 because qa_report.json has {err_n} error(s)."
    elif warn_n > 0 and c["require_zero_qa_warnings"]:
        rating_cap = min(rating_cap, 8.9)
        cap_reason = f"Capped at 8.9/10 because qa_report.json has {warn_n} warning(s)."

    if ref_cap < rating_cap:
        rating_cap = ref_cap
        cap_reason = f"{cap_reason} {ref_reason}".strip() if cap_reason else ref_reason
    elif ref_cap < 10.0 and ref_reason and ref_cap == rating_cap:
        cap_reason = f"{cap_reason} {ref_reason}".strip() if cap_reason else ref_reason

    return {
        "available": True,
        "pass": passed,
        "errors_count": err_n,
        "warnings_count": warn_n,
        "total_tris": int(qa.get("total_tris") or 0),
        "ground_z": qa.get("ground_z"),
        "size_m": qa.get("size_m"),
        "qa_score": score,
        "ref_score": ref_score,
        "rating_cap": rating_cap,
        "cap_reason": cap_reason,
        "errors": errors[:12],
        "warnings": warnings[:12],
    }


def load_review_history(asset_dir: str | Path) -> dict[str, Any]:
    """Load `<asset_dir>/reviews/review_history.json` (returning an empty structured history if absent)."""
    ad = Path(asset_dir).resolve()
    cfg = get_review_config(ad)
    hist_path = ad / "reviews" / "review_history.json"
    data = _load_json(hist_path)
    if not data:
        spec = _load_json(ad / "asset_spec.json")
        return {
            "schema": "velum-forge/review-history/v1",
            "asset_slug": spec.get("slug") or ad.name,
            "asset_title": spec.get("title") or ad.name.replace("_", " ").title(),
            "config": cfg,
            "iterations": [],
            "latest_rating": None,
            "best_rating": None,
            "status": "NOT_STARTED",
            "progression_sheet": None,
        }
    data["config"] = cfg
    return data


def snapshot_iteration_renders(asset_dir: str | Path, iteration: int | None = None) -> dict[str, Any]:
    """Archive current `renders/*.png` and `qa_report.json` into `<asset_dir>/reviews/iter_XX/`."""
    ad = Path(asset_dir).resolve()
    hist = load_review_history(ad)
    if iteration is None:
        existing_iters = [int(it.get("iteration", 0)) for it in hist.get("iterations", [])]
        next_iter = (max(existing_iters) + 1) if existing_iters else 1
        # If iter_XX already exists without being logged yet, reuse that folder cleanly
        iter_num = next_iter
    else:
        iter_num = max(1, int(iteration))

    snap_dir = ad / "reviews" / f"iter_{iter_num:02d}"
    snap_dir.mkdir(parents=True, exist_ok=True)

    copied_images: list[str] = []
    renders_dir = ad / "renders"
    if renders_dir.is_dir():
        for png in sorted(renders_dir.glob("*.png")):
            dst = snap_dir / png.name
            shutil.copy2(png, dst)
            copied_images.append(str(dst.resolve()))

    # Also capture previews if renders/ was empty
    if not copied_images and (ad / "previews").is_dir():
        for png in sorted((ad / "previews").glob("*.png")):
            dst = snap_dir / png.name
            shutil.copy2(png, dst)
            copied_images.append(str(dst.resolve()))

    qa_src = find_latest_qa_report(ad)
    qa_dst_str = None
    if qa_src and qa_src.is_file():
        qa_dst = snap_dir / "qa_report.json"
        shutil.copy2(qa_src, qa_dst)
        qa_dst_str = str(qa_dst.resolve())

        # Also copy contact sheets from `.qa-out` if they weren't in `renders/`
        for name_src, name_dst in (
            ("contact_sheet_material.png", "qa_contact_material.png"),
            ("contact_sheet_diagnostic.png", "qa_contact_diagnostic.png"),
            ("contact_sheet_arch_audit.png", "contact_sheet_arch_audit.png"),
            ("contact_sheet_ugc_audit.png", "contact_sheet_ugc_audit.png"),
            ("crop_audit.png", "crop_audit.png"),
            ("ref_comparison.png", "ref_comparison.png"),
        ):
            src_img = qa_src.parent / name_src
            dst_img = snap_dir / name_dst
            if src_img.is_file() and not dst_img.is_file():
                shutil.copy2(src_img, dst_img)
                copied_images.append(str(dst_img.resolve()))

    # Pick the best representative thumbnail for this iteration
    primary_thumb = None
    for preferred in (
        "ref_comparison.png",
        "interior_and_hero_sheet.png",
        "baked_closeup.png",
        "qa_contact_material.png",
        "variants_lineup.png",
    ):
        cand = snap_dir / preferred
        if cand.is_file():
            primary_thumb = str(cand.resolve())
            break
    if not primary_thumb and copied_images:
        primary_thumb = copied_images[0]

    return {
        "iteration": iter_num,
        "snapshot_dir": str(snap_dir.resolve()),
        "images": sorted(set(copied_images)),
        "primary_image": primary_thumb,
        "qa_report": qa_dst_str,
    }


def parse_defect_spec(raw: str | dict[str, Any]) -> dict[str, str]:
    """Parse either a dict defect or `'Category|severity|Description|Fix'` pipe-delimited string."""
    if isinstance(raw, dict):
        sev = str(raw.get("severity") or "major").lower().strip()
        if sev not in ("critical", "major", "minor"):
            sev = "major"
        return {
            "category": str(raw.get("category") or "General").strip() or "General",
            "severity": sev,
            "description": str(raw.get("description") or "").strip(),
            "fix_action": str(raw.get("fix_action") or "").strip(),
        }

    parts = [p.strip() for p in str(raw).split("|")]
    if len(parts) >= 4:
        cat, sev, desc, fix = parts[0], parts[1].lower(), parts[2], parts[3]
    elif len(parts) == 3:
        cat, sev, desc, fix = parts[0], parts[1].lower(), parts[2], ""
    elif len(parts) == 2:
        cat, sev, desc, fix = parts[0], "major", parts[1], ""
    else:
        cat, sev, desc, fix = "General", "major", parts[0], ""
    if sev not in ("critical", "major", "minor"):
        sev = "major"
    return {"category": cat or "General", "severity": sev, "description": desc, "fix_action": fix}


def format_iteration_markdown(entry: dict[str, Any], target_score: float = 10.0) -> str:
    """Format an iteration review in crisp, honest, scannable markdown."""
    it_num = entry.get("iteration", 1)
    rating = float(entry.get("honest_rating", 0.0))
    delta = entry.get("delta_from_previous")
    delta_txt = f" ({delta:+.1f} from Iteration {it_num - 1})" if isinstance(delta, (int, float)) else ""

    lines = [f"### Iteration {it_num} Review — Honest Rating: {rating:.1f} / 10{delta_txt}", ""]

    summary = str(entry.get("summary") or "").strip()
    strengths = [str(s).strip() for s in (entry.get("strengths") or []) if str(s).strip()]
    defects = [parse_defect_spec(d) for d in (entry.get("defects") or [])]
    qa_snap = entry.get("qa_snapshot") or {}

    if summary:
        lines.append(summary)
        lines.append("")

    if strengths:
        lines.append("**What Improved / Strengths:**")
        for s in strengths:
            lines.append(f"- {s}")
        lines.append("")

    if defects:
        lead = (
            f"**Defects Holding It Back from {target_score:.1f}/10:**"
            if rating < target_score
            else "**Minor Notes / Polish Opportunities:**"
        )
        lines.append(lead)
        for d in defects:
            sev = d["severity"].upper()
            fix_s = f" -> *Fix:* {d['fix_action']}" if d["fix_action"] else ""
            lines.append(f"- **[{sev}] {d['category']}**: {d['description']}{fix_s}")
        lines.append("")

    if qa_snap.get("available"):
        badge = "PASS" if qa_snap.get("pass") else "FAIL"
        lines.append(
            f"- **Geometric QA Gate (`qa_report.json`)**: `{badge}` "
            f"(Errors: `{qa_snap.get('errors_count', 0)}`, Warnings: `{qa_snap.get('warnings_count', 0)}`, "
            f"Tris: `{qa_snap.get('total_tris', 0):,}`)"
        )
        if entry.get("cap_reason"):
            lines.append(f"  - *{entry['cap_reason']}*")
        lines.append("")

    rubric = entry.get("rubric_scores") or {}
    if rubric:
        rubric_parts = [f"{k.replace('_', ' ').title()}: `{float(v):.1f}`" for k, v in rubric.items()]
        lines.append("**Rubric Breakdown:** " + " | ".join(rubric_parts))
        lines.append("")

    lines.append(f"**Verdict:** `{entry.get('verdict', 'ITERATE')}` (Target: `{target_score:.1f} / 10`)")
    return "\n".join(lines).strip() + "\n"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["arialbd.ttf", "segoeuib.ttf", "consolab.ttf"]
        if bold
        else ["arial.ttf", "segoeui.ttf", "consola.ttf"]
    )
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in candidates:
        p = fonts_dir / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _fit_image(im: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = im.size
    scale = min(target_w / max(src_w, 1), target_h / max(src_h, 1))
    nw = max(1, int(round(src_w * scale)))
    nh = max(1, int(round(src_h * scale)))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (target_w, target_h), (12, 16, 25))
    canvas.paste(resized, ((target_w - nw) // 2, (target_h - nh) // 2))
    return canvas


def compose_iteration_progression_sheet(asset_dir: str | Path) -> str | None:
    """Compose `<asset_dir>/reviews/iteration_progression.png` comparing all logged iterations."""
    ad = Path(asset_dir).resolve()
    hist = load_review_history(ad)
    iters = hist.get("iterations") or []
    if not iters:
        return None

    cfg = hist.get("config") or DEFAULT_REVIEW_CONFIG
    target = 10.0
    title = hist.get("asset_title") or ad.name

    shown = iters[-4:]  # Show up to 4 most recent iterations cleanly side-by-side
    cols = len(shown)
    tile_w, tile_h = 540, 340
    header_h = 80
    card_top_h = 58
    card_bot_h = 112
    pad = 18
    gap = 16

    card_w = tile_w
    card_h = card_top_h + tile_h + card_bot_h
    canvas_w = pad * 2 + cols * card_w + (cols - 1) * gap
    canvas_h = header_h + pad * 2 + card_h

    canvas = Image.new("RGB", (canvas_w, canvas_h), _BG)
    draw = ImageDraw.Draw(canvas)

    f_title = _load_font(22, bold=True)
    f_sub = _load_font(14, bold=False)
    f_card = _load_font(17, bold=True)
    f_pill = _load_font(16, bold=True)
    f_small = _load_font(13, bold=False)

    # Top header
    draw.rectangle([0, 0, canvas_w, header_h], fill=_HEADER)
    draw.line([(0, header_h - 1), (canvas_w, header_h - 1)], fill=_BORDER, width=2)
    draw.text((pad, 14), f"{title}  |  ITERATION PROGRESSION & HONEST RATINGS", fill=_TEXT, font=f_title)
    scores_trail = "  ->  ".join(f"Iter {it['iteration']}: {float(it['honest_rating']):.1f}/10" for it in iters)
    draw.text(
        (pad, 47),
        f"Target: {target:.1f} / 10 (Strict)   |   Status: {hist.get('status', 'IN_PROGRESS')}   |   Trajectory: {scores_trail}",
        fill=_MUTED,
        font=f_sub,
    )

    for idx, it in enumerate(shown):
        x0 = pad + idx * (card_w + gap)
        y0 = header_h + pad
        rating = float(it.get("honest_rating", 0.0))
        delta = it.get("delta_from_previous")
        qa_snap = it.get("qa_snapshot") or {}
        defects = it.get("defects") or []

        draw.rounded_rectangle([x0, y0, x0 + card_w, y0 + card_h], radius=10, fill=_CARD, outline=_BORDER, width=2)

        # Card header bar
        pill_col = _GREEN if rating >= target else (_AMBER if rating >= 7.0 else _RED)
        draw.text((x0 + 14, y0 + 12), f"ITERATION {it['iteration']}", fill=_CYAN, font=f_card)
        if isinstance(delta, (int, float)):
            d_col = _GREEN if delta >= 0 else _RED
            draw.text((x0 + 14, y0 + 35), f"{delta:+.1f} vs previous", fill=d_col, font=f_small)
        else:
            draw.text((x0 + 14, y0 + 35), "Baseline pass", fill=_MUTED, font=f_small)

        # Score pill
        score_txt = f"{rating:.1f} / 10"
        sw, sh = _text_size(draw, score_txt, f_pill)
        pw = sw + 24
        ph = 32
        px0 = x0 + card_w - pw - 12
        py0 = y0 + 13
        draw.rounded_rectangle([px0, py0, px0 + pw, py0 + ph], radius=8, fill=pill_col)
        draw.text((px0 + 12, py0 + (ph - sh) // 2 - 1), score_txt, fill=_INK, font=f_pill)

        # Image tile (with universal fallback discovery inside archived reviews/iter_XX/)
        img_path = it.get("primary_image") or ""
        if not (img_path and os.path.isfile(img_path)):
            cand_dir = ad / "reviews" / f"iter_{int(it.get('iteration', 0)):02d}"
            if cand_dir.is_dir():
                for pref in (
                    "ref_comparison.png",
                    "interior_and_hero_sheet.png",
                    "qa_contact_material.png",
                    "hero_front_34.png",
                    "blender-render-check.png",
                    "baked_closeup.png",
                ):
                    cand = cand_dir / pref
                    if cand.is_file():
                        img_path = str(cand.resolve())
                        break
        if img_path and os.path.isfile(img_path):
            with Image.open(img_path) as im:
                tile = _fit_image(im.convert("RGB"), tile_w - 4, tile_h)
            canvas.paste(tile, (x0 + 2, y0 + card_top_h))
        else:
            draw.rectangle([x0 + 2, y0 + card_top_h, x0 + card_w - 2, y0 + card_top_h + tile_h], fill=(12, 16, 25))
            msg = "No render snapshot archived"
            mw, mh = _text_size(draw, msg, f_sub)
            draw.text((x0 + (card_w - mw) // 2, y0 + card_top_h + (tile_h - mh) // 2), msg, fill=_MUTED, font=f_sub)

        # Card footer: QA summary + top defects
        fy = y0 + card_top_h + tile_h + 10
        if qa_snap.get("available"):
            qa_lbl = f"QA: {'PASS' if qa_snap.get('pass') else 'FAIL'} ({qa_snap.get('errors_count', 0)}E / {qa_snap.get('warnings_count', 0)}W)"
            qa_col = _GREEN if (qa_snap.get("pass") and qa_snap.get("warnings_count", 0) == 0) else (_AMBER if qa_snap.get("pass") else _RED)
        else:
            qa_lbl = "QA: Not recorded"
            qa_col = _MUTED
        draw.text((x0 + 14, fy), f"{qa_lbl}   |   Defects: {len(defects)}   |   {it.get('verdict', '')}", fill=qa_col, font=f_small)

        for d_idx, d_item in enumerate(defects[:3]):
            d = parse_defect_spec(d_item)
            line = f"• [{d['severity'].upper()}] {d['category']}: {d['description']}"
            if len(line) > 76:
                line = line[:73] + "..."
            draw.text((x0 + 14, fy + 22 + d_idx * 22), line, fill=_TEXT, font=f_small)
        if not defects:
            draw.text((x0 + 14, fy + 26), "• No defects flagged on this iteration.", fill=_GREEN, font=f_small)

    out_path = ad / "reviews" / "iteration_progression.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".tmp.png")
    canvas.save(tmp_path, format="PNG")
    os.replace(tmp_path, out_path)
    # Also mirror into renders/ so Showroom thumbnail strip shows it automatically
    renders_copy = ad / "renders" / "iteration_progression.png"
    if (ad / "renders").is_dir():
        try:
            shutil.copy2(out_path, renders_copy)
        except OSError:
            pass
    return str(out_path.resolve())


def record_iteration_review(
    asset_dir: str | Path,
    *,
    honest_rating: float | None = None,
    rubric_scores: dict[str, float] | None = None,
    summary: str = "",
    strengths: list[str] | None = None,
    defects: list[str | dict[str, Any]] | None = None,
    renders_inspected: list[str] | None = None,
    qa_report_path: str | Path | None = None,
    snapshot_renders: bool = True,
    iteration: int | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Record an honest structured review for an iteration, update logs, and render progression sheet."""
    ad = Path(asset_dir).resolve()
    cfg = get_review_config(ad)
    hist = load_review_history(ad)
    existing = list(hist.get("iterations") or [])

    if iteration is None:
        it_num = (max(int(x.get("iteration", 0)) for x in existing) + 1) if existing else 1
    else:
        it_num = max(1, int(iteration))

    if snapshot_renders:
        snap = snapshot_iteration_renders(ad, iteration=it_num)
    else:
        # Still discover already-archived renders & qa_report.json in reviews/iter_XX/ (from `vforge qa --snapshot-iteration`)
        snap_dir = ad / "reviews" / f"iter_{it_num:02d}"
        arch_imgs = (
            [str(p.resolve()) for p in sorted(snap_dir.glob("*.png")) if p.name != "iteration_progression.png"]
            if snap_dir.is_dir()
            else []
        )
        prim = None
        for pref in ("ref_comparison.png", "interior_and_hero_sheet.png", "baked_closeup.png", "qa_contact_material.png", "variants_lineup.png"):
            cand = snap_dir / pref
            if cand.is_file():
                prim = str(cand.resolve())
                break
        if not prim and arch_imgs:
            prim = arch_imgs[0]
        arch_qa = snap_dir / "qa_report.json"
        snap = {
            "iteration": it_num,
            "snapshot_dir": str(snap_dir.resolve()),
            "images": arch_imgs,
            "primary_image": prim,
            "qa_report": str(arch_qa.resolve()) if arch_qa.is_file() else None,
        }

    # Load QA report & asset_spec
    spec_doc = _load_json(ad / "asset_spec.json")
    qa_file = Path(qa_report_path) if qa_report_path else (Path(snap["qa_report"]) if snap.get("qa_report") else find_latest_qa_report(ad))
    qa_data = _load_json(qa_file) if (qa_file and qa_file.is_file()) else None
    qa_snap = score_qa_report(
        qa_data,
        cfg,
        asset_spec=spec_doc,
        asset_dir=ad,
        renders_inspected=renders_inspected or snap.get("images"),
    )

    # Normalize rubric scores (supporting canonical keys + friendly aliases) & compute rating
    clean_rubric: dict[str, float] = {}
    if isinstance(rubric_scores, dict) and rubric_scores:
        for raw_k, raw_v in rubric_scores.items():
            if raw_v is None:
                continue
            rk = str(raw_k).strip().lower()
            canon = rk if rk in DEFAULT_RUBRIC_WEIGHTS else RUBRIC_ALIASES.get(rk)
            if canon:
                val = round(max(0.0, min(10.0, float(raw_v))), 1)
                clean_rubric[canon] = min(clean_rubric[canon], val) if canon in clean_rubric else val
    if qa_snap["available"] and "geometric_qa" not in clean_rubric:
        clean_rubric["geometric_qa"] = qa_snap["qa_score"]
    if qa_snap.get("ref_score") is not None and "reference_fidelity" not in clean_rubric:
        clean_rubric["reference_fidelity"] = qa_snap["ref_score"]

    if honest_rating is not None:
        raw_rating = round(max(0.0, min(10.0, float(honest_rating))), 1)
    elif clean_rubric:
        weights = cfg.get("rubric_weights") or DEFAULT_RUBRIC_WEIGHTS
        num = sum(clean_rubric[k] * weights.get(k, 0.1) for k in clean_rubric)
        den = sum(weights.get(k, 0.1) for k in clean_rubric)
        raw_rating = round(num / max(den, 1e-6), 1)
    else:
        raw_rating = qa_snap["qa_score"]

    parsed_defects = [parse_defect_spec(d) for d in (defects or []) if d]
    clean_strengths = [str(s).strip() for s in (strengths or []) if str(s).strip()]

    # Apply objective QA gate cap + subscore parity cap + unresolved-defect cap so flawed builds NEVER claim 10/10
    final_rating = min(raw_rating, qa_snap["rating_cap"])
    cap_reason = qa_snap["cap_reason"] if final_rating < raw_rating else ""

    low_subs = sorted(k for k, v in clean_rubric.items() if float(v) < 10.0)
    if low_subs and final_rating >= 10.0:
        final_rating = min(final_rating, 9.5)
        s_msg = (
            f"Capped at 9.5/10 because rubric subscore(s) {', '.join(low_subs)} are below 10.0 — "
            "all 3D props, textures, and architecture must genuinely reach 10.0/10."
        )
        cap_reason = f"{cap_reason} {s_msg}".strip()

    # For architectural buildings/scenes (or whenever rubric scores are supplied), require explicit
    # prop_craft AND texture_fidelity == 10.0 AND close-up macro/audit evidence before allowing 10.0/10!
    is_building_asset = str(spec_doc.get("kind") or "").strip().lower() in ("building", "arch")
    if final_rating >= 10.0 and (is_building_asset or bool(rubric_scores)):
        missing_prop_subs = [k for k in ("prop_craft", "texture_fidelity") if k not in clean_rubric]
        if missing_prop_subs:
            final_rating = min(final_rating, 9.0)
            m_msg = (
                f"Capped at 9.0/10 because mandatory subscore(s) {', '.join(missing_prop_subs)} were not explicitly "
                "evaluated — 10/10 reviews MUST score prop_craft and texture_fidelity after close-up inspection!"
            )
            cap_reason = f"{cap_reason} {m_msg}".strip()

    if final_rating >= 10.0 and is_building_asset:
        inspected_all = [str(p).lower() for p in (renders_inspected or snap.get("images") or [])]
        has_macro_proof = (
            bool(qa_data and (qa_data.get("arch_audit_sheet") or int(qa_data.get("prop_macro_count") or 0) > 0))
            or any(k in p for p in inspected_all for k in ("macro", "arch_audit", "prop_macro", "interior_and_hero"))
        )
        if not has_macro_proof:
            final_rating = min(final_rating, 8.5)
            p_msg = (
                "Capped at 8.5/10 because NO close-up prop/architectural macro audit sheet was generated or inspected — "
                "never approve 10.0/10 from distant wide views alone!"
            )
            cap_reason = f"{cap_reason} {p_msg}".strip()

    if parsed_defects and final_rating >= 10.0:
        final_rating = 9.5
        d_msg = "Capped at 9.5/10 because unresolved defect(s) remain — fix all defects before approving 10.0/10."
        cap_reason = f"{cap_reason} {d_msg}".strip()

    prev_entries = [x for x in existing if int(x.get("iteration", 0)) < it_num]
    prev_rating = float(prev_entries[-1]["honest_rating"]) if prev_entries else None
    delta = round(final_rating - prev_rating, 1) if prev_rating is not None else None

    target = 10.0
    max_iters = int(cfg.get("max_iterations", 0))
    qa_ok = (
        (not qa_snap["available"])
        or (
            (qa_snap["errors_count"] == 0 or not cfg["require_zero_qa_errors"])
            and (qa_snap["warnings_count"] == 0 or not cfg["require_zero_qa_warnings"])
        )
    )

    if final_rating >= 10.0 and qa_ok and len(parsed_defects) == 0:
        verdict = "APPROVED"
    else:
        verdict = "ITERATE"

    entry: dict[str, Any] = {
        "iteration": it_num,
        "timestamp": _utc_now_iso(),
        "honest_rating": final_rating,
        "raw_rating": raw_rating,
        "cap_reason": cap_reason,
        "delta_from_previous": delta,
        "target_score": target,
        "verdict": verdict,
        "summary": str(summary or "").strip(),
        "strengths": clean_strengths,
        "defects": parsed_defects,
        "rubric_scores": clean_rubric,
        "qa_snapshot": qa_snap,
        "snapshot_dir": snap["snapshot_dir"],
        "primary_image": snap["primary_image"],
        "renders_inspected": renders_inspected or snap["images"],
        "notes": str(notes or "").strip(),
    }
    entry["markdown"] = format_iteration_markdown(entry, target_score=target)

    # Replace if re-logging same iteration number, otherwise append sorted
    updated = [x for x in existing if int(x.get("iteration", 0)) != it_num]
    updated.append(entry)
    updated.sort(key=lambda x: int(x.get("iteration", 0)))

    reviews_dir = ad / "reviews"
    reviews_dir.mkdir(parents=True, exist_ok=True)
    _write_json(reviews_dir / f"iteration_{it_num:02d}.json", entry)

    hist["iterations"] = updated
    hist["latest_rating"] = updated[-1]["honest_rating"]
    hist["best_rating"] = max(float(x["honest_rating"]) for x in updated)
    hist["status"] = updated[-1]["verdict"]
    hist["config"] = cfg
    _write_json(reviews_dir / "review_history.json", hist)

    # Write combined human-readable REVIEW_LOG.md
    max_iter_label = "Unlimited until 10.0 / 10" if max_iters <= 0 else str(max_iters)
    md_header = [
        f"# Velum Forge Iterative Review Log — {hist.get('asset_title', ad.name)}",
        "",
        f"- **Iterative Mode Enabled:** `{cfg['enabled']}`",
        f"- **Target Honest Rating:** `{target:.1f} / 10` (Strict — Never Proceed Below 10.0 | Cap: `{max_iter_label}`)",
        f"- **Current Status:** `{hist['status']}` | **Latest Rating:** `{hist['latest_rating']:.1f} / 10` | **Best:** `{hist['best_rating']:.1f} / 10`",
        "",
        "---",
        "",
    ]
    md_body = "\n---\n\n".join(x.get("markdown") or format_iteration_markdown(x, target) for x in updated)
    (reviews_dir / "REVIEW_LOG.md").write_text("\n".join(md_header) + md_body, encoding="utf-8")

    # Compose visual progression contact sheet
    sheet_path = compose_iteration_progression_sheet(ad)
    if sheet_path:
        hist["progression_sheet"] = sheet_path
        _write_json(reviews_dir / "review_history.json", hist)

    return entry


def build_next_iteration_prompt(asset_dir: str | Path) -> str:
    """Build a targeted AI critique & refinement prompt from the latest review + `qa_report.json`."""
    from .references import DETAIL_TIER_PRESETS, normalize_detail_overrides, normalize_detail_tier

    ad = Path(asset_dir).resolve()
    spec = _load_json(ad / "asset_spec.json")
    hist = load_review_history(ad)
    cfg = hist.get("config") or get_review_config(ad)
    iters = hist.get("iterations") or []
    title = spec.get("title") or ad.name.replace("_", " ").title()
    slug = spec.get("slug") or ad.name
    target = 10.0
    hp_on = bool(spec.get("high_poly_uncapped", False))
    bot_on = bool(spec.get("include_botanics", False))
    roads_on = bool(spec.get("include_roads", False))
    lods_on = bool(spec.get("generate_lods", False))
    variants_on = bool(spec.get("generate_variants", False))
    detail_tier = normalize_detail_tier(
        spec.get("detail_tier"),
        high_poly=hp_on if "detail_tier" not in spec else False,
    )
    tier_meta = DETAIL_TIER_PRESETS[detail_tier]
    detail_overrides = normalize_detail_overrides(spec.get("detail_overrides"))

    qa_profile = "game" if hp_on else str(spec.get("qa_profile", "roblox"))
    qa_flags = f"--profile {qa_profile}"
    if hp_on:
        qa_flags += " --high-poly --max-tris 0"
    elif qa_profile == "game":
        qa_flags += " --max-tris 300000"
    qa_flags += f" --forward-axis +Y --detail-tier {detail_tier} --snapshot-iteration"

    strict_rule = (
        "\n- **Strict Always-10/10 & Anti-Grade-Inflation Calibration Rule:** Rate yourself brutally honestly from `0` to `10` "
        "ONLY after inspecting close-up (`15–50 cm`) hero prop & product macro tiles (`contact_sheet_arch_audit.png` Section 5) — "
        "NEVER score from distant room shots alone!\n"
        "  - **`0.0–3.5 / 10`**: ANY clipped/twisted handle, buried/sunken fruit/prop (`> 30%` inside solid blocks), raw untextured Lego blocks on checkout/shelf racks, "
        "harsh 6–10 sided faceted jugs/fruit/pouches, blank white scale dial, gooseneck faucet with NO sink basin, clipped sign text, inverted-normal island, or collapsed zero-UV faces.\n"
        "  - **`4.0–6.5 / 10`**: Correct silhouette from room distance, but flat clip-art labels, chopped text on box sides, raw cube tabs, or coarse facets visible in close-up macros.\n"
        "  - **`7.0–8.5 / 10`**: Clean sculpted silhouettes & illustrated labels up close with minor shading, spacing, or material polish still needed.\n"
        "  - **`9.0–9.5 / 10`**: Near-AAA craft with 1 minor polish defect left in a close-up macro (MUST KEEP ITERATING!).\n"
        "  - **`10.0 / 10` (STRICT)**: `0` QA errors/warnings AND EVERY single hero prop, retail product, fixture, appliance, and architectural seam looks genuinely sculpted, crisp, smooth, and bug-free in close-up macros!\n"
    )
    opt_in_lines = [
        f"  - `include_botanics`: `{'ON' if bot_on else 'OFF'}`"
        + ("" if bot_on else " — NEVER add trees, palms, planters, hedges, or foliage."),
        f"  - `include_roads`: `{'ON' if roads_on else 'OFF'}`"
        + ("" if roads_on else " — Keep building walls flush at `Z = 0.0000 m` with ZERO apron, road, curb, streetlamp, or hydrant."),
        f"  - `generate_lods`: `{'ON' if lods_on else 'OFF'}`"
        + ("" if lods_on else " — Do NOT generate `LOD1–LOD3` or `lod_comparison_sheet.png`."),
        f"  - `generate_variants`: `{'ON' if variants_on else 'OFF'}`"
        + ("" if variants_on else " — Bake ONLY 1 primary finish (`variants_count: 1`); skip alternate palettes and `variants_lineup.png`."),
    ]
    opt_in_block = "- **Active Opt-In Scope Boundaries (Respect Strictly):**\n" + "\n".join(opt_in_lines) + "\n"
    ovr_txt = (
        f" | Overrides: `{json.dumps(detail_overrides)}`"
        if detail_overrides
        else ""
    )
    detail_block = (
        f"- **Active Detail Tier & Cohesion Gate (`{detail_tier}` — {tier_meta['label']}):** "
        f"Hero segs `>= {tier_meta['hero_segs']}`, tube/small segs `>= {tier_meta['tube_segs']}`, "
        f"arch fillet `>= {tier_meta['arch_fillet_segs']}`, bevel segs `{tier_meta['bevel_segs']}`, "
        f"`build123d` deflection `({tier_meta['cad_linear_deflection']} m, {tier_meta['cad_angular_deflection']} rad)` "
        f"(cap `{tier_meta['cad_max_tris_per_prop']:,}` tris/CAD prop), `min N_eff >= {tier_meta['min_n_eff']}`, "
        f"`max R_razor <= {int(round(tier_meta['max_razor_ratio'] * 100))}%`, cross-asset `P90/P10 <= {tier_meta['max_spread_ratio']:g}x`{ovr_txt}. "
        "Detail disparity is a HARD QA ERROR — never mix hyper-dense CAD utility props next to crude cube/cylinder hero props!\n"
    )
    hp_critic_note = (
        "- **High-Poly Uncapped Critic Floor:** NEVER slash radial segments"
        + (" or botanical density" if bot_on else "")
        + " to chase a tri limit (`--max-tris 0` is uncapped). "
        "Faceted low-segment cylinders (`<= 10` segs on hero props)"
        + (", sparse stick-like palms," if bot_on else "")
        + " or un-beveled boxy trim are `[MAJOR]` defects blocking `10.0 / 10`.\n"
        if hp_on
        else ""
    )
    ref_urls = list(spec.get("reference_urls") or [])
    web_on = bool(spec.get("allow_web_research", False) or ref_urls)
    web_note = (
        "- **Web & Location Research (`ON`):** Verify umbrellas, awnings, signage, rooftop HVAC, and interior fixtures against "
        + (", ".join(f"`{u}`" for u in ref_urls) if ref_urls else "official site / Google Maps Street View")
        + " via web search and stage any newly discovered photo angles with `vforge add-ref`.\n"
        if web_on
        else ""
    )
    is_arch = str(spec.get("kind") or "") in ("building", "arch")
    macro_gate = (
        "- **Mandatory Macro Close-Up Craft Gate (Before Approving `10.0 / 10`):** Render and visually inspect close-up macro views of: "
        "(1) **continuous welded walls, parapets & mitered trim (`vflib.arch`)** (zero `±4 mm` box-stacking ledges, zero open parapet step-down cavities, zero curved-corner slab poke-throughs, zero checkerboard breeze blocks, zero pole/LED streetlight arm clips), "
        "(2) **real through-wall openings & usable doors (`vflib.doors`)** (zero backdoors pasted onto solid walls, separate hinge-pivot entry leaves with `3–4 mm` gap + overlapping T-astragal, animated multi-panel sectional bay doors that bend around the elbow and seal flush shut), "
        "(3) **patio/bistro chairs, couches/banquettes & balcony seating** (use `vflib.quadflow.add_parisian_bistro_chair`, `add_parisian_bistro_table`, `add_swivel_barstool`, `add_lounge_armchair`, `add_channel_tufted_banquette` — verify `hypot(leg_x, leg_y) == R_seat` with curved legs entering the seat hoop cleanly, ZERO floating seat-to-leg air gaps, ZERO flat chopped top stubs, ZERO blocky brick couches or stick-wire frames, and NEVER merged into wall/window meshes), "
        "(4) **every light/lamp** (glowing bulb/lens/flame MUST be a separate mesh object tagged `sc_role=\"neon\"` for Roblox `Neon`, and canopies/downlights/sconces MUST mount flush with zero ceiling or wall clipping), "
        "(5) **3D stepped framed paintings & bar joints** (`add_mitered_frame(..., front_inset=0.007, step_depth=0.009)` + brass fillet + recessed mat + realistic fine-art prints; 4-spoke offset torus footrest rings, zero-overhang cast T-collars, bolted backrest flanges), and "
        "(6) **ALL 3D asset props, retail products & textured materials** (NEVER approve `10.0/10` if ANY merchandise/shelf/counter/bar/kitchen products are basic untextured cubes, flat cylinders, or smooth spheres — use `vflib.props` sculpted bottles/cans/cartons/jugs/pouches/produce/bakery with crisp printed label atlases; use `vflib.mats.make_wall_aligned_coords()` on vertical brick/subway-tile walls; isolate small high-detail tile backsplashes into dedicated `vf_asset_set`s so 2K baking stays razor-sharp; and verify ZERO interior hoods/cabinets/fixtures overlap architectural window apertures!).\n"
        if is_arch
        else "- **Mandatory Close-Up Inspection:** Inspect macro close-ups of EVERY 3D prop's sculpted silhouette & printed/PBR texture fidelity (zero basic untextured cubes/cylinders/spheres), joints, thin walls, separate emissive bulb meshes (`sc_role=\"neon\"` on any lights), grounding (`Z=0.0000 m`), and seams before approving `10.0 / 10`.\n"
    )

    if not iters:
        next_it = 1
        return (
            f"Run **Iteration 1 Honest Review** on **{title}** (`{ad}`):\n\n"
            f"1. Visually inspect every rendered image in `{ad / 'renders'}` (especially `ref_comparison.png`, `qa_contact_material.png`, and `qa_contact_diagnostic.png`) directly against all reference photos in `{ad / 'references'}`.\n"
            f"2. Check `qa_report.json` (from `vforge qa \"{ad / f'build_{slug}.py'}\" {qa_flags}`) for any floating parts, z-fighting, UV overlaps, inverted normals, detail-consistency errors, door/opening defects, or tri budget violations.\n"
            f"3. Give an **honest 0.0-10.0 rating** (no grade inflation — call out primitive blobs, boxy props, wall holes, solid-wall backdoors, ceiling-clipped lights, merged furniture, disconnected joints, clipping, signage issues, or flat materials explicitly).\n"
            f"4. Log the review with:\n"
            f"   `vforge review log \"{ad}\" --score <X.X> --summary \"...\" --strength \"...\" --defect \"Category|major|Defect description|Exact fix\"`\n"
            f"5. Fix every defect and keep iterating until **Honest Rating == 10.0 / 10** and **QA = PASS (0 Errors, 0 Warnings)**.{strict_rule}{opt_in_block}{detail_block}{hp_critic_note}{web_note}{macro_gate}"
        )

    last = iters[-1]
    next_it = int(last["iteration"]) + 1
    defects = [parse_defect_spec(d) for d in (last.get("defects") or [])]
    defect_lines = "\n".join(
        f"  {i}. **[{d['severity'].upper()}] {d['category']}**: {d['description']}"
        + (f" — *Fix:* {d['fix_action']}" if d["fix_action"] else "")
        for i, d in enumerate(defects, 1)
    ) or "  - (Push silhouette, micro-bevels, interior craft, cohesive detail density & PBR realism to true 10.0 / 10.)"

    qa_snap = last.get("qa_snapshot") or {}
    qa_lines = ""
    if qa_snap.get("errors") or qa_snap.get("warnings"):
        e_txt = "\n".join(f"  - [ERROR] {e}" for e in qa_snap.get("errors", []))
        w_txt = "\n".join(f"  - [WARN]  {w}" for w in qa_snap.get("warnings", []))
        qa_lines = f"\n**Unresolved Geometric QA Gate Items (`qa_report.json`):**\n{e_txt}\n{w_txt}\n"

    focus = f"\n**Additional Review Focus:** {cfg['focus_notes']}\n" if cfg.get("focus_notes") else ""

    return (
        f"Execute **Iteration {next_it} Refinement** for Velum Forge asset **{title}** (`{slug}` in `{ad}`):\n\n"
        f"- **Previous Honest Rating:** `{float(last['honest_rating']):.1f} / 10` (Iteration {last['iteration']})\n"
        f"- **Target Honest Rating:** `{target:.1f} / 10` (Strict — Do Not Proceed Below `10.0 / 10`)\n"
        f"- **Archived Previous Renders:** `{last.get('snapshot_dir', ad / 'reviews')}`\n"
        f"{focus}{strict_rule}{opt_in_block}{detail_block}{hp_critic_note}{web_note}{macro_gate}\n"
        f"**Mandatory Defects to Fix in Iteration {next_it}:**\n{defect_lines}\n"
        f"{qa_lines}\n"
        f"**Verification & Logging Steps After Rebuilding:**\n"
        f"1. Re-run `vforge qa \"{ad / f'build_{slug}.py'}\" {qa_flags}`.\n"
        f"2. Visually inspect all updated renders + `renders/ref_comparison.png` + close-up macro views against every reference photo.\n"
        f"3. Write an honest Iteration {next_it} Review (stating score delta vs `{float(last['honest_rating']):.1f}/10`, what improved, and any remaining defects) and log it via:\n"
        f"   `vforge review log \"{ad}\" --score <X.X> --summary \"...\" --strength \"...\" --defect \"Category|severity|Description|Fix\"`\n"
        f"4. NEVER proceed to Stage 5 baking below `10.0 / 10` — keep iterating until **Honest Rating == 10.0 / 10**, `0` unresolved defects, and **QA PASS (0 Errors, 0 Warnings)**."
    )
