from __future__ import annotations

import json
import math
from pathlib import Path

from tools.reanalyze_policy3_metrics import enrich_session
from tools.simulate_policy3_foundation import simulate


def archseed(width: int = 8000, depth: int = 6000) -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "project": {"name": "Anonymous Fixture"},
        "units": "mm",
        "building": {
            "footprint": {"width": width, "depth": depth},
            "levels": [{"name": "Level 1", "height": 3000}],
            "roof": {"type": "flat", "parapetHeight": 0},
            "openings": [],
        },
    }


def test_reanalysis_enriches_copy_without_recalculating_saved_score(
    tmp_path: Path,
) -> None:
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_text(json.dumps(archseed()), encoding="utf-8")
    source = {
        "candidates": [
            {
                "candidate_index": 1,
                "json_path": str(candidate_path),
                "final_validation_status": "VALID",
                "quality_score": 73,
            }
        ]
    }
    enriched, loaded, unavailable = enrich_session(
        source,
        repository_root=tmp_path,
    )
    assert loaded == 1
    assert unavailable == 0
    assert "candidate_quality_metrics" not in source["candidates"][0]
    assert enriched["candidates"][0]["quality_score"] == 73
    assert (
        enriched["candidates"][0]["candidate_quality_metrics"][
            "calculation_status"
        ]
        == "COMPLETE"
    )
    assert enriched["policy3_metrics_reanalysis"]["saved_scores_recalculated"] is False


def test_reanalysis_handles_missing_candidate_json_without_stopping(
    tmp_path: Path,
) -> None:
    source = {
        "candidates": [
            {
                "candidate_index": 1,
                "json_path": "missing.json",
                "final_validation_status": "VALID",
            }
        ]
    }
    enriched, loaded, unavailable = enrich_session(
        source,
        repository_root=tmp_path,
    )
    assert loaded == 0
    assert unavailable == 1
    assert (
        enriched["candidates"][0]["candidate_quality_metrics"][
            "calculation_status"
        ]
        == "NOT_CALCULATED"
    )


def candidate(index: int, width: int, depth: int) -> dict:
    perimeter = 2.0 * (width + depth)
    area = float(width * depth)
    aspect = max(width, depth) / min(width, depth)
    return {
        "candidate_index": index,
        "final_validation_status": "VALID",
        "selected": index == 1,
        "candidate_quality_metrics": {
            "candidate_quality_metrics_schema_version": "2.0",
            "geometry_quality_metrics_schema_version": "1.0",
            "footprint_quality_metrics_schema_version": "1.0",
            "footprint": {
                "normalized_compactness": 4.0 * math.pi * area / perimeter**2,
                "footprint_aspect_deviation": math.log(aspect),
            },
            "opening_assignment": {
                "opening_geometry_completeness_ratio": 1.0,
                "wall_assignment_coverage_ratio": 1.0,
            },
            "warnings": [],
        },
        "opening_quality_metrics": {"warnings": []},
    }


def test_policy3_simulation_is_design_only_and_does_not_select() -> None:
    documents = [
        {
            "candidates": [
                candidate(1, 8000, 6000),
                candidate(2, 12000, 3000),
            ]
        }
    ]
    original_selection = [
        item["selected"] for item in documents[0]["candidates"]
    ]
    report = simulate(documents)
    assert report["design_only"] is True
    assert report["proposed_policy_version"] == "3.0-draft"
    assert report["not_for_selection"] is True
    assert report["not_for_ranking"] is True
    assert report["saved_scores_recalculated"] is False
    assert set(report["proposals"]) == {
        "gate_geometry_continuous",
        "gate_geometry_data_integrity",
        "gate_warning_penalty",
    }
    assert report["proposals"]["gate_geometry_continuous"][
        "unique_score_count"
    ] == 2
    assert [
        item["selected"] for item in documents[0]["candidates"]
    ] == original_selection
