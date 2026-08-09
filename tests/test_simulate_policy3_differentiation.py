from __future__ import annotations

from copy import deepcopy

from tools.simulate_policy3_differentiation import simulate


def metrics(value: float, collision: float = 0.0) -> dict:
    return {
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
            "wall_coverage": {
                "calculation_status": "COMPLETE",
                "coverage_variance": value,
            },
            "collision_normalization": {
                "calculation_status": "COMPLETE",
                "collision_severity_index_diagnostic": collision,
            },
        },
    }


def candidate(index: int, value: float, *, selected: bool = False) -> dict:
    return {
        "candidate_index": index,
        "selected": selected,
        "final_validation_status": "VALID",
        "repair_status": "NOT_NEEDED",
        "candidate_differentiation_metrics": metrics(value),
        "candidate_quality_metrics": {
            "opening_assignment": {
                "opening_geometry_completeness_ratio": 1.0,
                "wall_assignment_coverage_ratio": 1.0,
                "level_reference_coverage_ratio": 1.0,
            }
        },
    }


def test_three_policy_proposals_are_design_only() -> None:
    documents = [
        {"candidates": [candidate(1, 0.0, selected=True), candidate(2, 0.1)]}
    ]
    original = deepcopy(documents)
    report = simulate(documents)

    assert report["design_only"] is True
    assert report["not_for_selection"] is True
    assert report["not_for_ranking"] is True
    assert report["saved_scores_recalculated"] is False
    assert set(report["proposals"]) == {
        "A_minimal_spatial",
        "B_spatial_plus_dimensions",
        "C_conservative_gate_spatial",
    }
    assert documents == original


def test_policy_trial_detects_session_difference_and_selection_agreement() -> None:
    report = simulate(
        [{"candidates": [candidate(1, 0.0, selected=True), candidate(2, 0.1)]}]
    )
    proposal = report["proposals"]["B_spatial_plus_dimensions"]
    assert proposal["candidate_count"] == 2
    assert proposal["unique_score_count"] == 2
    assert proposal["difference_session_rate"] == 1
    assert proposal["top_score_tie_rate"] == 0
    assert proposal["all_candidates_equal_session_rate"] == 0
    assert proposal["selected_highest_agreement_rate"] == 1
    assert proposal["component_variance"]["position"] > 0


def test_partial_metrics_are_not_scored_and_cannot_gain_from_missingness() -> None:
    incomplete = candidate(2, 0.0)
    incomplete["candidate_differentiation_metrics"]["calculation_status"] = "PARTIAL"
    report = simulate(
        [{"candidates": [candidate(1, 0.0, selected=True), incomplete]}]
    )
    assert report["proposals"]["A_minimal_spatial"]["candidate_count"] == 2
    assert report["proposals"]["B_spatial_plus_dimensions"]["candidate_count"] == 2
    assert report["proposals"]["C_conservative_gate_spatial"]["candidate_count"] == 1
    for proposal in report["proposals"].values():
        assert proposal["partial_handling"] == "NOT_SCORED"


def test_minimal_proposal_uses_only_position_and_spacing() -> None:
    incomplete_dimensions = candidate(2, 0.1)
    incomplete_dimensions["candidate_differentiation_metrics"]["components"][
        "dimensions"
    ]["calculation_status"] = "PARTIAL"
    report = simulate(
        [{"candidates": [candidate(1, 0.0), incomplete_dimensions]}]
    )
    assert report["proposals"]["B_spatial_plus_dimensions"]["candidate_count"] == 1
    assert report["proposals"]["A_minimal_spatial"]["candidate_count"] == 2
