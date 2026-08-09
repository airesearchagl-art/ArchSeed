from __future__ import annotations

import json
from copy import deepcopy

import pytest

from tools.analyze_policy3_ground_truth import (
    ANALYSIS_VERSION,
    analyze_labeled_records,
    analyze_manipulations,
    build_blind_review_pack,
    load_saved_valid_candidates,
)
from tools.policy3_quality_fixtures import (
    archseed,
    build_manipulation_fixtures,
    build_pathological_fixtures,
    evaluate_candidate,
    evaluate_pathological_fixtures,
    opening,
)
from tools.policy3_quality_ground_truth import (
    QUALITY_GROUND_TRUTH_SCHEMA_VERSION,
    create_ground_truth_record,
    validate_ground_truth_record,
)


CREATED_AT = "2026-08-09T00:00:00Z"


def test_ground_truth_schema_serializes_without_score_fields() -> None:
    record = create_ground_truth_record(
        archseed([opening(1000)]),
        candidate_reference="fixture:serialization",
        source="synthetic_fixture",
        reviewer_type="deterministic_fixture",
        created_at=CREATED_AT,
    )
    restored = json.loads(json.dumps(record))

    assert validate_ground_truth_record(restored) == record
    assert record["schema_version"] == QUALITY_GROUND_TRUTH_SCHEMA_VERSION == "1.0"
    assert record["score_independent"] is True
    assert "v3_score" not in record
    assert "quality_score" not in record
    assert ANALYSIS_VERSION == "0.10"


def test_reason_codes_have_deterministic_semantic_order() -> None:
    result = create_ground_truth_record(
        archseed([opening(100), opening(100)]),
        candidate_reference="fixture:ordered-reasons",
        source="synthetic_fixture",
        reviewer_type="deterministic_fixture",
        created_at=CREATED_AT,
    )

    assert result["reason_codes"] == [
        "VALID_GEOMETRY",
        "EXTREME_EDGE_PLACEMENT",
        "DUPLICATE_OPENINGS",
    ]


def test_all_pathological_acceptance_fixtures_match_contract() -> None:
    results = evaluate_pathological_fixtures()

    assert len(results) == 16
    assert all(result["expected_label_matches"] for result in results)
    assert {result["ground_truth"]["label"] for result in results} == {
        "ACCEPT",
        "REVIEW",
        "REJECT",
    }


@pytest.mark.parametrize(
    ("name", "label", "reason"),
    [
        ("exact_duplicate_openings", "REJECT", "DUPLICATE_OPENINGS"),
        ("complete_overlap_same_wall", "REJECT", "OVERLAPPING_OPENINGS"),
        ("containment_overlap", "REJECT", "OVERLAPPING_OPENINGS"),
        ("partial_overlap", "REVIEW", "PARTIAL_OVERLAP_REVIEW"),
        ("out_of_bounds_opening", "REJECT", "OUT_OF_BOUNDS_OPENING"),
        ("unresolved_wall_reference", "REJECT", "UNRESOLVED_WALL_REFERENCE"),
        ("unresolved_level", "REJECT", "UNRESOLVED_LEVEL_REFERENCE"),
    ],
)
def test_pathological_labels_and_reasons(name: str, label: str, reason: str) -> None:
    fixture = build_pathological_fixtures()[name]
    result = evaluate_candidate(fixture["candidate"], candidate_reference=f"fixture:{name}")

    assert result["ground_truth"]["label"] == label
    assert reason in result["ground_truth"]["reason_codes"]


def test_touching_is_distinct_from_overlap() -> None:
    result = evaluate_candidate(
        build_pathological_fixtures()["touching_only"]["candidate"],
        candidate_reference="fixture:touching",
    )

    assert result["ground_truth"]["label"] == "ACCEPT"
    assert result["ground_truth"]["diagnostics"]["touching_pair_count"] == 1
    assert result["ground_truth"]["diagnostics"]["partial_overlap_pair_count"] == 0


@pytest.mark.parametrize(
    "name",
    [
        "repeated_dimensions_without_collision",
        "perfectly_even_spacing",
        "asymmetric_valid_placement",
        "dimension_variation_valid",
    ],
)
def test_uniform_and_varied_valid_cases_can_be_accept(name: str) -> None:
    fixture = build_pathological_fixtures()[name]
    result = evaluate_candidate(fixture["candidate"], candidate_reference=f"fixture:{name}")

    assert result["ground_truth"]["label"] == "ACCEPT"
    assert result["ground_truth"]["reason_codes"] == ["VALID_GEOMETRY"]


def test_missing_geometry_and_zero_openings_remain_distinct() -> None:
    fixtures = build_pathological_fixtures()
    missing = evaluate_candidate(fixtures["missing_required_geometry"]["candidate"], candidate_reference="fixture:missing")
    zero = evaluate_candidate(fixtures["zero_openings_schema_legal"]["candidate"], candidate_reference="fixture:zero")

    assert missing["ground_truth"]["label"] == "REJECT"
    assert "INCOMPLETE_REQUIRED_GEOMETRY" in missing["ground_truth"]["reason_codes"]
    assert zero["validation_status"] == "VALID"
    assert zero["ground_truth"]["label"] == "REVIEW"
    assert "NO_OPENINGS_FOR_REVIEW" in zero["ground_truth"]["reason_codes"]


def test_manipulation_analysis_detects_quality_inversion() -> None:
    analysis = analyze_manipulations(build_manipulation_fixtures())

    assert analysis["case_count"] == 10
    assert analysis["quality_inversion_count"] >= 2
    assert "same_position" in {case["case_name"] for case in analysis["inversions"]}
    assert all("SHADOW_SCORE_QUALITY_INVERSION" in case["diagnostic_codes"] for case in analysis["inversions"])
    assert analysis["production_score_or_warning_changed"] is False


def _labeled(reference: str, label: str, score: float | None, *, source: str = "synthetic_fixture") -> dict:
    record = create_ground_truth_record(
        archseed([opening(1000)]),
        candidate_reference=reference,
        source=source,
        reviewer_type="deterministic_fixture",
        created_at=CREATED_AT,
    )
    record["label"] = label
    return {"candidate_reference": reference, "ground_truth": record, "v3_score": score}


def test_pairwise_agreement_disagreement_tie_and_review() -> None:
    records = [
        _labeled("accept", "ACCEPT", 80),
        _labeled("review", "REVIEW", 70),
        _labeled("reject", "REJECT", 70),
        _labeled("reject-high", "REJECT", 90),
    ]
    analysis = analyze_labeled_records(records)
    pairwise = analysis["pairwise_label_score_agreement"]

    assert pairwise["comparable_pair_count"] == 5
    assert pairwise["agreement_count"] == 2
    assert pairwise["disagreement_count"] == 2
    assert pairwise["tie_count"] == 1
    assert pairwise["production_ranking_created"] is False
    overlap = analysis["accept_reject_score_overlap"]
    assert overlap["false_positive_style_reject_count"] == 1
    assert overlap["false_negative_style_accept_count"] == 1
    assert overlap["production_threshold_selected"] is False


def test_missing_label_and_mixed_sources_are_counted_without_inference() -> None:
    records = [
        _labeled("fixture", "ACCEPT", 80),
        _labeled("saved", "REVIEW", 75, source="offline_saved_candidate"),
        {"candidate_reference": "old", "v3_score": 50},
    ]
    analysis = analyze_labeled_records(records)

    assert analysis["quality_ground_truth_distribution"] == {
        "ACCEPT": 1,
        "REVIEW": 1,
        "UNLABELED": 1,
    }
    assert analysis["label_source_distribution"] == {
        "offline_saved_candidate": 1,
        "synthetic_fixture": 1,
    }
    assert analysis["human_reviewed_candidate_count"] == 0


def test_pathological_high_score_uses_relative_accept_reference_not_threshold() -> None:
    fixtures = evaluate_pathological_fixtures()
    analysis = analyze_labeled_records(fixtures)["pathological_high_score_analysis"]

    assert analysis["count"] >= 2
    assert analysis["fixed_score_threshold_used"] is False
    assert analysis["production_warning_added"] is False


def test_blind_review_pack_hides_scores_and_ground_truth() -> None:
    candidate = archseed([opening(1000)])
    evaluated = evaluate_candidate(candidate, candidate_reference="saved:1")
    evaluated.update({"candidate": candidate, "model_id": "m1", "prompt_id": "p1", "generation_condition_id": "baseline"})
    pack = build_blind_review_pack([evaluated])
    rendered_items = json.dumps(pack["items"]).lower()

    assert pack["blind_to_v3_score"] is True
    assert pack["human_review_performed"] is False
    assert "v3_score" not in rendered_items
    assert "quality_score" not in rendered_items
    assert "ground_truth" not in rendered_items
    assert "score_total" not in rendered_items


def test_old_session_without_generation_metadata_remains_compatible(tmp_path) -> None:
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_text(json.dumps(archseed([opening(1000)])), encoding="utf-8")
    session_path = tmp_path / "old.candidates.session.json"
    session_path.write_text(
        json.dumps(
            {
                "model_id": "legacy-model",
                "prompt_id": "legacy-prompt",
                "candidates": [
                    {
                        "json_path": str(candidate_path),
                        "final_validation_status": "VALID",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    records, failures = load_saved_valid_candidates([session_path], created_at=CREATED_AT)

    assert failures == []
    assert len(records) == 1
    assert records[0]["generation_condition_id"] == "unreported"
    assert records[0]["ground_truth"]["source"] == "offline_saved_candidate"


def test_ground_truth_record_rejects_non_independent_or_unordered_data() -> None:
    record = create_ground_truth_record(
        archseed([opening(1000)]),
        candidate_reference="fixture:invalid-contract",
        source="synthetic_fixture",
        reviewer_type="deterministic_fixture",
        created_at=CREATED_AT,
    )
    dependent = deepcopy(record)
    dependent["score_independent"] = False
    unordered = deepcopy(record)
    unordered["reason_codes"] = ["DUPLICATE_OPENINGS", "VALID_GEOMETRY"]

    with pytest.raises(ValueError, match="Score-independent"):
        validate_ground_truth_record(dependent)
    with pytest.raises(ValueError, match="deterministic"):
        validate_ground_truth_record(unordered)
