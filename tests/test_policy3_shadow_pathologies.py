from __future__ import annotations

import pytest

from tools.candidate_differentiation_metrics import (
    calculate_candidate_differentiation_metrics,
)
from tools.candidate_opening_quality import calculate_opening_quality_metrics
from tools.candidate_policy3_metrics import calculate_policy3_foundation_metrics
from tools.candidate_quality_score_v3 import calculate_quality_score_v3
from tools.policy3_score_analysis import analyze_pathological_fixtures
from tools.validate_archseed import validate_archseed


def opening(
    offset: float,
    *,
    opening_type: str = "window",
    width: float = 1000,
    height: float = 1000,
    sill: float = 900,
) -> dict:
    return {
        "type": opening_type,
        "level": "Level 1",
        "wall": "north",
        "offset_mm": offset,
        "width_mm": width,
        "height_mm": height,
        "sill_height_mm": sill,
    }


def archseed(openings: list[dict]) -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "project": {"name": "Policy 3 shadow pathology fixture"},
        "units": "mm",
        "building": {
            "footprint": {"width": 10_000, "depth": 8_000},
            "levels": [{"name": "Level 1", "height": 3000}],
            "roof": {"type": "flat", "parapetHeight": 300},
            "openings": openings,
        },
    }


def evaluate(value: dict) -> dict:
    validate_archseed(value)
    opening_metrics = calculate_opening_quality_metrics(
        value, validation_status="VALID"
    )
    quality_metrics = calculate_policy3_foundation_metrics(
        value, validation_status="VALID"
    )
    differentiation_metrics = calculate_candidate_differentiation_metrics(
        value, validation_status="VALID"
    )
    score = calculate_quality_score_v3(
        final_validation_status="VALID",
        opening_quality_metrics=opening_metrics,
        candidate_quality_metrics=quality_metrics,
        candidate_differentiation_metrics=differentiation_metrics,
    )
    return {
        "final_validation_status": "VALID",
        "opening_quality_metrics": opening_metrics,
        "candidate_quality_metrics": quality_metrics,
        "candidate_differentiation_metrics": differentiation_metrics,
        **score,
    }


def warning_codes(result: dict) -> set[str]:
    return {
        warning["code"]
        for warning in result["opening_quality_metrics"]["warnings"]
    }


def test_identical_duplicate_openings_can_receive_shadow_score_100() -> None:
    result = evaluate(archseed([opening(1000), opening(1000)]))
    components = result["score_components"]

    assert result["final_validation_status"] == "VALID"
    assert result["score_policy_status"] == "SHADOW"
    assert result["score_gate"]["passed"] is True
    assert result["score_total"] == 100.0
    assert components["position"]["raw_value"] == 0
    assert components["spacing"]["raw_value"] == 0
    assert components["dimension_dispersion"]["raw_value"] == 0
    assert result["opening_quality_metrics"]["collision"][
        "exact_duplicate_pair_count"
    ] == 1
    assert "EXACT_DUPLICATE_OPENINGS_DETECTED" in warning_codes(result)
    assert any("Collision" in warning for warning in result["score_warnings"])


def test_overlapping_identical_size_openings_keep_near_maximum_shadow_score() -> None:
    result = evaluate(archseed([opening(1000), opening(1200)]))
    collision = result["opening_quality_metrics"]["collision"]

    assert result["score_total"] == pytest.approx(99.96002)
    assert result["score_components"]["spacing"]["raw_value"] == 0
    assert result["score_components"]["dimension_dispersion"]["raw_value"] == 0
    assert collision["overlapping_pair_count"] == 1
    assert "OVERLAPPING_OPENINGS_DETECTED" in warning_codes(result)
    assert any("Collision" in warning for warning in result["score_warnings"])


def test_same_position_repeated_openings_can_receive_shadow_score_100() -> None:
    result = evaluate(
        archseed(
            [
                opening(1000, opening_type="window"),
                opening(1000, opening_type="door"),
            ]
        )
    )
    collision = result["opening_quality_metrics"]["collision"]

    assert result["score_total"] == 100.0
    assert collision["exact_duplicate_pair_count"] == 0
    assert collision["overlapping_pair_count"] == 1
    assert result["score_gate"]["passed"] is True


def test_perfectly_uniform_spacing_receives_full_spacing_weight() -> None:
    result = evaluate(
        archseed([opening(1000), opening(3000), opening(5000)])
    )
    spacing = result["score_components"]["spacing"]

    assert spacing["raw_value"] == 0
    assert spacing["normalized_value"] == 1
    assert spacing["weighted_score"] == 35
    assert result["score_total"] == pytest.approx(90.637134)


def test_identical_dimensions_receive_full_dimension_weight() -> None:
    result = evaluate(
        archseed([opening(1000), opening(2500), opening(6000)])
    )
    dimensions = result["score_components"]["dimension_dispersion"]

    assert dimensions["raw_value"] == 0
    assert dimensions["normalized_value"] == 1
    assert dimensions["weighted_score"] == 25


def test_pathological_analysis_preserves_gate_warning_and_breakdown() -> None:
    duplicate = evaluate(archseed([opening(1000), opening(1000)]))
    overlap = evaluate(archseed([opening(1000), opening(1200)]))
    analysis = analyze_pathological_fixtures(
        {"identical_duplicate": duplicate, "overlap": overlap}
    )

    assert analysis["policy_status"] == "SHADOW"
    assert analysis["quality_correctness_validated"] is False
    assert analysis["fixture_count"] == 2
    duplicate_result = analysis["fixtures"]["identical_duplicate"]
    assert duplicate_result["score_total"] == 100
    assert duplicate_result["exact_duplicate_pair_count"] == 1
    assert duplicate_result["score_gate"]["passed"] is True
    assert duplicate_result["high_score_proves_quality"] is False
