"""Unit tests for Velum Forge v2.6 Dynamic Budget-Aware & Reference-Driven Density System."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_spec = importlib.util.spec_from_file_location("vf_detail", REPO_ROOT / "engine" / "blender" / "vflib" / "detail.py")
detail = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(detail)

from velum_forge import review  # noqa: E402


def test_dynamic_density_escalates_unused_ugc_budget_on_curved_ref(tmp_path: Path) -> None:
    (tmp_path / "asset_spec.json").write_text(
        json.dumps(
            {
                "kind": "ugc",
                "qa_profile": "roblox-ugc",
                "qa_max_tris": 4000,
                "detail_tier": "high",
                "references": [{"filename": "ref.jpg"}],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "renders").mkdir()
    (tmp_path / "renders" / "ref_verify_report.json").write_text(
        json.dumps({"normal_audit": {"ref_curved_frac": 0.64}}),
        encoding="utf-8",
    )

    plan = detail.compute_dynamic_density_plan(asset_dir=tmp_path, base_tris=1940)
    assert plan["escalated"] is True
    assert plan["max_tris"] == 4000
    assert plan["ref_curved_frac"] == 0.64
    assert plan["hero_segs"] >= 36
    assert plan["hero_segs"] % 4 == 0
    assert plan["max_ring_segs_ceiling"] >= plan["hero_segs"]
    assert plan["roll_rings"] >= 5


def test_dynamic_density_respects_tight_budget() -> None:
    plan = detail.compute_dynamic_density_plan(
        base_tier="high",
        max_tris=4000,
        base_tris=3820,
        ref_curved_frac=0.64,
        profile="roblox-ugc",
    )
    assert plan["escalated"] is False
    assert plan["hero_segs"] == 24


def test_review_caps_underbudget_faceted_curved_asset() -> None:
    qa = {
        "pass": True,
        "errors": [],
        "warnings": [],
        "total_tris": 1940,
        "budget_density": {
            "enabled": True,
            "total_tris": 1940,
            "max_tris": 4000,
            "utilization_pct": 48.5,
            "unused_tris": 2060,
            "ref_curved_frac": 0.64,
            "max_ring_segs": 24,
            "underbudget_faceted": True,
            "errors": ["UNDER-BUDGET FACETED SILHOUETTE"],
            "warnings": [],
        },
    }
    scored = review.score_qa_report(qa)
    assert scored["rating_cap"] <= 8.0
    assert "under-budget faceted silhouette" in scored["cap_reason"]
