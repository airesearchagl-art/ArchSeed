from __future__ import annotations

from copy import deepcopy

import pytest

from tools.candidate_quality_score_v3 import calculate_quality_score_v3


def inputs(value: float = 0.0) -> dict:
    return {
        "final_validation_status": "VALID",
        "opening_quality_metrics": {
            "opening_quality_metrics_schema_version": "1.0",
            "calculation_status": "COMPLETE",
        },
        "candidate_quality_metrics": {
            "candidate_quality_metrics_schema_version": "2.0",
            "calculation_status": "COMPLETE",
            "opening_assignment": {
                "opening_geometry_completeness_ratio": 1.0,
                "wall_assignment_coverage_ratio": 1.0,
                "level_reference_coverage_ratio": 1.0,
            },
        },
        "candidate_differentiation_metrics": {
            "candidate_differentiation_metrics_schema_version": "1.0",
            "calculation_status": "COMPLETE",
            "components": {
                "position": {
                    "calculation_status": "COMPLETE",
                    "normalized_center_position_variance": value,
                },
                "spacing": {
                    "calculation_status": "COMPLETE",
                    "normalized_gap_variance": value,
                },
                "dimensions": {
                    "calculation_status": "COMPLETE",
                    "width_coefficient_of_variation": value,
                    "height_coefficient_of_variation": value,
                    "area_coefficient_of_variation": value,
                },
                "collision_normalization": {
                    "calculation_status": "COMPLETE",
                    "collision_severity_index_diagnostic": 0.0,
                },
            },
        },
    }


def score(data: dict) -> dict:
    return calculate_quality_score_v3(**data)


def test_complete_candidate_has_versioned_three_component_score() -> None:
    result = score(inputs())

    assert result["score_status"] == "SCORED"
    assert result["score_total"] == 100.0
    assert result["score_max"] == 100.0
    assert result["quality_score"] == result["score_total"]
    assert result["quality_score_version"] == "3.0"
    assert result["scoring_policy_id"] == "archseed-policy3-spatial-quality"
    assert result["scoring_policy_version"] == "3.0"
    assert result["breakdown_schema_version"] == "3"
    assert result["score_policy_status"] == "SHADOW"
    assert result["selection_eligible"] is False
    assert result["ranking_eligible"] is False
    assert result["quality_correctness_validated"] is False
    assert set(result["score_components"]) == {
        "position",
        "spacing",
        "dimension_dispersion",
    }
    assert sum(
        component["weight"] for component in result["score_components"].values()
    ) == 100.0
    assert round(
        sum(
            component["weighted_score"]
            for component in result["score_components"].values()
        ),
        6,
    ) == result["score_total"]
    assert result["score_gate"]["missing_weight_redistribution"] is False
    assert result["score_gate"]["passed"] is True
    assert result["repair_handling"] == "OUTSIDE_SCORE"
    assert list(result["score_components"]) == [
        "position",
        "spacing",
        "dimension_dispersion",
    ]


def test_invalid_candidate_is_not_scored() -> None:
    data = inputs()
    data["final_validation_status"] = "INVALID"
    result = score(data)
    assert result["score_status"] == "NOT_SCORED_INVALID"
    assert result["score_total"] is None


def test_missing_metric_document_is_not_scored() -> None:
    data = inputs()
    data["candidate_differentiation_metrics"] = None
    assert score(data)["score_status"] == "NOT_SCORED_METRICS_UNAVAILABLE"


def test_unsupported_source_schema_is_not_scored() -> None:
    data = inputs()
    data["candidate_quality_metrics"][
        "candidate_quality_metrics_schema_version"
    ] = "9.0"
    result = score(data)
    assert result["score_status"] == "NOT_SCORED_UNSUPPORTED"
    assert result["source_metric_schema_versions"][
        "candidate_quality_metrics"
    ] == "9.0"


@pytest.mark.parametrize(
    "component", ["position", "spacing", "dimensions"]
)
def test_required_partial_component_is_not_scored(component: str) -> None:
    data = inputs()
    data["candidate_differentiation_metrics"]["components"][component][
        "calculation_status"
    ] = "PARTIAL"
    assert score(data)["score_status"] == "NOT_SCORED_INCOMPLETE"


def test_partial_optional_metrics_are_scored_with_warning() -> None:
    data = inputs(0.1)
    data["candidate_differentiation_metrics"]["calculation_status"] = "PARTIAL"
    result = score(data)
    assert result["score_status"] == "SCORED"
    assert any("Optional" in warning for warning in result["score_warnings"])


def test_completeness_is_gate_not_component() -> None:
    data = inputs()
    data["candidate_quality_metrics"]["opening_assignment"][
        "wall_assignment_coverage_ratio"
    ] = 0.5
    result = score(data)
    assert result["score_status"] == "NOT_SCORED_INCOMPLETE"
    assert result["score_components"] == {}


def test_collision_is_warning_only_and_does_not_change_total() -> None:
    baseline = inputs(0.1)
    collision = deepcopy(baseline)
    collision["candidate_differentiation_metrics"]["components"][
        "collision_normalization"
    ]["collision_severity_index_diagnostic"] = 0.75

    baseline_result = score(baseline)
    collision_result = score(collision)
    assert collision_result["score_total"] == baseline_result["score_total"]
    assert any("Collision" in warning for warning in collision_result["score_warnings"])


def test_score_is_deterministic_and_keeps_raw_values() -> None:
    data = inputs(0.125)
    first = score(data)
    second = score(deepcopy(data))
    assert first == second
    assert first["score_components"]["position"]["raw_value"] == 0.125
    assert first["score_total"] == pytest.approx(43.550282)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_required_values_are_not_scored(value: float) -> None:
    data = inputs()
    data["candidate_differentiation_metrics"]["components"]["position"][
        "normalized_center_position_variance"
    ] = value
    result = score(data)
    assert result["score_status"] == "NOT_SCORED_METRICS_UNAVAILABLE"
    assert result["score_total"] is None


def test_not_calculated_metrics_are_not_scored() -> None:
    data = inputs()
    data["candidate_differentiation_metrics"]["calculation_status"] = (
        "NOT_CALCULATED"
    )
    assert score(data)["score_status"] == "NOT_SCORED_METRICS_UNAVAILABLE"


def test_negative_variance_is_outside_raw_domain_and_not_scored() -> None:
    result = score(inputs(-1.0))
    assert result["score_status"] == "NOT_SCORED_UNSUPPORTED"
    assert result["score_total"] is None


def test_warning_order_is_deterministic() -> None:
    data = inputs(0.1)
    data["candidate_differentiation_metrics"]["calculation_status"] = "PARTIAL"
    data["candidate_differentiation_metrics"]["components"][
        "collision_normalization"
    ]["collision_severity_index_diagnostic"] = 0.5
    result = score(data)
    assert result["score_warnings"] == sorted(result["score_warnings"])
