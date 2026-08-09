from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tools.analyze_candidate_scores import (
    analyze_candidate_differentiation_metrics,
    analyze_candidate_fingerprint_diversity,
    analyze_differentiation_session_variation,
    analyze_candidate_quality_metrics,
    analyze_opening_quality,
    analyze_score_distribution,
    build_analysis_report,
    expand_input_paths,
    main,
    normalize_candidate_record,
    normalize_repair_status,
    print_analysis_summary,
)
from tools.candidate_quality_score import calculate_quality_score
from tools.generate_candidates_with_lmstudio import select_best_candidate


ROOT = Path(__file__).resolve().parents[1]
ANALYZER = ROOT / "tools" / "analyze_candidate_scores.py"


def candidate(
    index: int,
    score: float | None,
    *,
    score_status: str = "COMPLETE",
    metrics_status: str = "COMPLETE",
    validation: str = "VALID",
    repair: str | None = "NOT_NEEDED",
    selected: bool | None = None,
    warnings: list[str] | None = None,
    breakdown: dict | None = None,
    score_version: str | None = None,
    opening_quality: dict | None = None,
    candidate_quality: dict | None = None,
    quality_metrics: dict | None = None,
    differentiation_metrics: dict | None = None,
    fingerprints: dict | None = None,
) -> dict:
    record = {
        "candidate_index": index,
        "json_path": f"C:/private/user/generated/candidate_{index:02d}.json",
        "final_validation_status": validation,
        "quality_metrics_status": metrics_status,
        "quality_score": score,
        "quality_score_status": score_status,
        "quality_score_breakdown": breakdown
        if breakdown is not None
        else {
            "base": {"points": 50, "reason": "Base score"},
            "validation": {"points": 20, "reason": "VALID"},
            "custom": {"points": 3.5, "reason": "Fixture"},
        },
        "quality_score_warnings": warnings or [],
    }
    if repair is not None:
        record["repair_status"] = repair
    if selected is not None:
        record["selected"] = selected
    if score_version is not None:
        record["quality_score_version"] = score_version
    if opening_quality is not None:
        record["opening_quality_metrics"] = opening_quality
    if candidate_quality is not None:
        record["candidate_quality_metrics"] = candidate_quality
    if quality_metrics is not None:
        record["quality_metrics"] = quality_metrics
    if differentiation_metrics is not None:
        record["candidate_differentiation_metrics"] = differentiation_metrics
    if fingerprints is not None:
        record["candidate_fingerprints"] = fingerprints
    return record


def fingerprints(raw: str, structural: str, coarse: str) -> dict:
    return {
        "candidate_fingerprint_schema_version": "1.0",
        "calculation_status": "COMPLETE",
        "raw_fingerprint": raw,
        "structural_fingerprint": structural,
        "coarse_fingerprint": coarse,
        "warnings": [],
    }


def write_document(
    path: Path,
    candidates: list,
    *,
    session: bool = True,
    selected_index: int | None = 1,
    model_id: str | None = None,
    prompt_id: str | None = None,
) -> dict:
    payload = {
        "candidate_count": len(candidates),
        "candidates": candidates,
        "selected_candidate": (
            f"C:/private/user/generated/candidate_{selected_index:02d}.json"
            if selected_index is not None
            else None
        ),
    }
    if session:
        payload.update(
            {
                "user_prompt": "fixture",
                "generator_mode": "lmstudio_local_multiple_candidates",
                "created_at": "2026-07-19T00:00:00Z",
            }
        )
    if model_id is not None:
        payload["model_id"] = model_id
    if prompt_id is not None:
        payload["prompt_id"] = prompt_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def report_for(tmp_path: Path, *documents: tuple[str, list, bool, int | None]) -> dict:
    paths = []
    for name, candidates, session, selected_index in documents:
        path = tmp_path / name
        write_document(
            path,
            candidates,
            session=session,
            selected_index=selected_index,
        )
        paths.append(path)
    return build_analysis_report(
        paths,
        generated_at="2026-07-19T00:00:00Z",
        cwd=tmp_path,
    )


def test_analyzes_single_session_json(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, 80), candidate(2, 100)], True, 1),
    )
    assert report["inputs"]["successfully_parsed_files"] == 1
    assert report["candidates"] == {"total": 2, "scored": 2, "unscored": 0}
    assert report["session_ties"]["sessions_analyzed"] == 1


def test_analyzes_summary_without_assuming_session_boundary(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("summary.json", [candidate(1, 100, selected=True)], False, 1),
    )
    assert report["candidates"]["scored"] == 1
    assert report["session_ties"]["sessions_analyzed"] == 0
    assert report["session_ties"]["files_without_session_boundary"] == 1


def test_summary_metadata_establishes_reliable_session_boundary(
    tmp_path: Path,
) -> None:
    path = tmp_path / "summary.json"
    write_document(
        path,
        [candidate(1, 90), candidate(2, 80)],
        session=False,
        model_id="local-model",
        prompt_id="anonymous-prompt",
    )
    report = build_analysis_report(
        [path],
        generated_at="2026-07-27T00:00:00Z",
        cwd=tmp_path,
    )
    assert report["session_ties"]["sessions_analyzed"] == 1
    assert report["opening_quality_session_variation"]["session_count"] == 1


def test_combines_multiple_mixed_input_files(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, 80)], True, 1),
        ("summary.json", [candidate(2, 90, selected=True)], False, 2),
    )
    assert report["inputs"]["total_input_files"] == 2
    assert report["candidates"]["total"] == 2


def test_fingerprint_diversity_counts_exact_structural_and_coarse_pairs() -> None:
    documents = [
        {
            "source_file": "session.json",
            "session_analyzable": True,
            "model_id": "model-a",
            "prompt_id": "prompt-a",
            "generation_metadata": {
                "temperature": 0,
                "seed_strategy": "fixed",
                "candidate_variation_strategy": "identical",
            },
            "records": [
                normalize_candidate_record(
                    candidate(1, 80, fingerprints=fingerprints("r1", "s1", "c1")),
                    source_file="session.json",
                    selected_candidate_path=None,
                ),
                normalize_candidate_record(
                    candidate(2, 80, fingerprints=fingerprints("r1", "s1", "c1")),
                    source_file="session.json",
                    selected_candidate_path=None,
                ),
                normalize_candidate_record(
                    candidate(3, 80, fingerprints=fingerprints("r3", "s3", "c1")),
                    source_file="session.json",
                    selected_candidate_path=None,
                ),
            ],
        }
    ]
    analysis = analyze_candidate_fingerprint_diversity(documents)
    session = analysis["sessions"][0]["analysis"]
    assert session["pair_count"] == 3
    assert session["fingerprint_comparable_pair_count"] == 3
    assert session["unique_raw_fingerprint_count"] == 2
    assert session["unique_structural_fingerprint_count"] == 2
    assert session["unique_coarse_fingerprint_count"] == 1
    assert session["identical_raw_pair_count"] == 1
    assert session["identical_raw_pair_rate_among_comparable"] == 1 / 3
    assert session["identical_coarse_pair_count"] == 3


def test_analysis_report_preserves_fingerprint_diversity(tmp_path: Path) -> None:
    path = tmp_path / "session.json"
    write_document(
        path,
        [
            candidate(1, 90, fingerprints=fingerprints("a", "x", "z")),
            candidate(2, 90, fingerprints=fingerprints("b", "y", "z")),
        ],
        session=True,
        model_id="model-a",
        prompt_id="prompt-a",
    )
    report = build_analysis_report([path], cwd=tmp_path)
    assert report["analysis_version"] == "0.8"
    session = report["candidate_fingerprint_diversity"]["sessions"][0]["analysis"]
    assert session["raw_diversity_rate"] == 1.0
    assert session["coarse_diversity_rate"] == 0.0


def test_status_validation_and_repair_distributions(tmp_path: Path) -> None:
    records = [
        candidate(1, 100, score_status="COMPLETE", repair="NOT_NEEDED"),
        candidate(2, 80, score_status="PARTIAL", repair="SUCCEEDED"),
        candidate(
            3,
            None,
            score_status="NOT_CALCULATED",
            validation="INVALID",
            repair=None,
        ),
        candidate(4, None, score_status="OTHER", validation="OTHER", repair="X"),
    ]
    records[2]["quality_metrics"] = {"repaired": False}
    report = report_for(tmp_path, ("session.json", records, True, 1))
    assert report["status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
        "NOT_CALCULATED": 1,
        "UNKNOWN": 1,
    }
    assert report["metrics_status_distribution"] == {
        "COMPLETE": 4,
        "PARTIAL": 0,
        "NOT_CALCULATED": 0,
        "UNKNOWN": 0,
    }
    assert report["validation_distribution"] == {
        "VALID": 2,
        "INVALID": 1,
        "OTHER_OR_UNKNOWN": 1,
    }
    assert report["repair_distribution"] == {
        "WITHOUT_REPAIR": 1,
        "AFTER_REPAIR": 1,
        "NOT_NEEDED": 1,
        "UNKNOWN": 1,
    }
    assert report["normalized_repair_status_distribution"] == (
        report["repair_distribution"]
    )
    assert report["raw_repair_status_distribution"] == {
        "NOT_NEEDED": 1,
        "SUCCEEDED": 1,
        "FAILED": 0,
        "NOT_APPLICABLE": 0,
        "UNKNOWN": 0,
        "absent": 1,
        "null": 0,
        "unsupported": 1,
    }
    assert report["raw_validation_status_distribution"] == {
        "VALID": 2,
        "INVALID": 1,
        "UNKNOWN": 0,
        "absent": 0,
        "null": 0,
        "unsupported": 1,
    }
    assert report["repair_success_candidate_count"] == 1
    assert report["repair_failed_candidate_count"] == 0
    assert report["repair_not_needed_candidate_count"] == 1
    assert report["repair_not_applicable_candidate_count"] == 0
    assert report["repair_unknown_candidate_count"] == 2


def test_raw_statuses_distinguish_absent_null_and_supported_values(
    tmp_path: Path,
) -> None:
    failed = candidate(1, None, validation="INVALID", repair="FAILED")
    not_applicable = candidate(
        2,
        None,
        validation="INVALID",
        repair="NOT_APPLICABLE",
    )
    explicit_unknown = candidate(
        3,
        None,
        validation="UNKNOWN",
        repair="UNKNOWN",
    )
    null_values = candidate(4, None)
    null_values["repair_status"] = None
    null_values["final_validation_status"] = None
    absent = candidate(5, None, repair=None)
    absent.pop("final_validation_status")

    report = report_for(
        tmp_path,
        (
            "session.json",
            [failed, not_applicable, explicit_unknown, null_values, absent],
            True,
            None,
        ),
    )

    assert report["raw_repair_status_distribution"] == {
        "NOT_NEEDED": 0,
        "SUCCEEDED": 0,
        "FAILED": 1,
        "NOT_APPLICABLE": 1,
        "UNKNOWN": 1,
        "absent": 1,
        "null": 1,
        "unsupported": 0,
    }
    assert report["raw_validation_status_distribution"] == {
        "VALID": 0,
        "INVALID": 2,
        "UNKNOWN": 1,
        "absent": 1,
        "null": 1,
        "unsupported": 0,
    }
    assert report["repair_failed_candidate_count"] == 1
    assert report["repair_not_applicable_candidate_count"] == 1
    assert report["repair_unknown_candidate_count"] == 3


def test_raw_statuses_are_grouped_by_model_prompt_and_session(
    tmp_path: Path,
) -> None:
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_document(
        first,
        [candidate(1, 80, repair="SUCCEEDED")],
        model_id="model-a",
        prompt_id="prompt-a",
    )
    write_document(
        second,
        [candidate(1, None, validation="INVALID", repair="FAILED")],
        model_id="model-b",
        prompt_id="prompt-b",
    )

    report = build_analysis_report(
        [first, second],
        generated_at="fixed",
        cwd=tmp_path,
    )

    assert report["status_analysis_by_model"]["model-a"][
        "raw_repair_status_distribution"
    ]["SUCCEEDED"] == 1
    assert report["status_analysis_by_prompt"]["prompt-b"][
        "raw_repair_status_distribution"
    ]["FAILED"] == 1
    assert len(report["status_analysis_by_session"]) == 2
    assert report["status_analysis_by_session"][0]["source_file"] == "first.json"


def test_score_distribution_statistics_and_frequency() -> None:
    records = [
        {"quality_score": 80.0},
        {"quality_score": 90.0},
        {"quality_score": 90.0},
        {"quality_score": 100.0},
    ]
    result = analyze_score_distribution(records)
    assert result["minimum"] == 80
    assert result["maximum"] == 100
    assert result["mean"] == 90
    assert result["median"] == 90
    assert result["standard_deviation"] == pytest.approx(7.0710678118654755)
    assert result["unique_score_count"] == 3
    assert result["score_frequency"] == {"80": 1, "90": 2, "100": 1}


def test_unversioned_score_records_remain_unversioned(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("legacy.json", [candidate(1, 100)], True, 1),
    )
    assert report["score_version_distribution"] == {"unversioned": 1}
    assert report["score_distributions_by_version"]["unversioned"]["count"] == 1


def test_v2_score_records_are_analyzed_by_version(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        (
            "v2.json",
            [
                candidate(1, 96, score_version="2.0"),
                candidate(2, 100, score_version="2.0"),
            ],
            True,
            1,
        ),
    )
    assert report["score_version_distribution"] == {"2.0": 2}
    assert report["score_distributions_by_version"]["2.0"]["score_frequency"] == {
        "96": 1,
        "100": 1,
    }
    partition = report["analysis_by_score_version"]["2.0"]
    assert partition["candidates"] == {"total": 2, "scored": 2, "unscored": 0}
    assert partition["score_distribution"]["standard_deviation"] == 2


def test_mixed_unversioned_and_v2_scores_warn_without_inference(
    tmp_path: Path,
) -> None:
    report = report_for(
        tmp_path,
        (
            "mixed.json",
            [
                candidate(1, 100),
                candidate(2, 96, score_version="2.0"),
            ],
            True,
            1,
        ),
    )
    assert report["score_version_distribution"] == {
        "2.0": 1,
        "unversioned": 1,
    }
    assert any(
        "Versioned and unversioned" in warning
        for warning in report["analysis_warnings"]
    )


def test_mixed_major_versions_warn_and_remain_separate(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        (
            "versions.json",
            [
                candidate(1, 100, score_version="1.0"),
                candidate(2, 96, score_version="2.0"),
            ],
            True,
            1,
        ),
    )
    assert set(report["score_distributions_by_version"]) == {"1.0", "2.0"}
    assert report["score_distribution_comparability"] == (
        "MIXED_VERSIONS_NOT_DIRECTLY_COMPARABLE"
    )
    assert report["session_ties"][
        "sessions_excluded_for_mixed_score_versions"
    ] == 1
    assert report["selection_observation"][
        "sessions_where_comparison_not_possible"
    ] == 1
    assert any(
        "Multiple quality score major versions" in warning
        for warning in report["analysis_warnings"]
    )
    assert report["combined_score_distribution_usage"] == (
        "DIAGNOSTIC_ONLY_USE_VERSION_PARTITIONS_FOR_COMPARISON"
    )


def test_same_major_versions_remain_comparable_but_separately_reported(
    tmp_path: Path,
) -> None:
    report = report_for(
        tmp_path,
        (
            "minor-versions.json",
            [
                candidate(1, 96, score_version="2.0"),
                candidate(2, 98, score_version="2.1"),
            ],
            True,
            2,
        ),
    )
    assert set(report["score_distributions_by_version"]) == {"2.0", "2.1"}
    assert report["score_distribution_comparability"] == (
        "COMPARABLE_WITHIN_MAJOR_VERSION"
    )
    assert report["session_ties"][
        "sessions_excluded_for_mixed_score_versions"
    ] == 0


def test_concentration_and_most_common_score(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        (
            "session.json",
            [candidate(1, 100), candidate(2, 100), candidate(3, 90)],
            True,
            1,
        ),
    )
    concentration = report["concentration"]
    assert concentration["score_100_count"] == 2
    assert concentration["score_100_rate"] == pytest.approx(2 / 3)
    assert concentration["most_common_score"] == 100
    assert concentration["most_common_score_rate"] == pytest.approx(2 / 3)


def test_session_top_tie_and_all_scores_equal(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("tie.json", [candidate(1, 100), candidate(2, 100)], True, 1),
        ("varied.json", [candidate(1, 80), candidate(2, 100)], True, 2),
    )
    ties = report["session_ties"]
    assert ties["sessions_with_multiple_scored_candidates"] == 2
    assert ties["sessions_with_top_score_tie"] == 1
    assert ties["top_score_tie_rate"] == 0.5
    assert ties["sessions_where_all_scored_candidates_equal"] == 1
    assert ties["all_candidates_equal_session_rate"] == 0.5
    assert ties["average_unique_scores_per_session"] == 1.5


@pytest.mark.parametrize(
    ("scores", "selected_index", "expected_key"),
    [
        ([100, 80], 1, "sessions_where_selected_had_highest_score"),
        ([80, 100], 1, "sessions_where_selected_did_not_have_highest_score"),
        ([100, 100], 1, "sessions_where_selected_tied_for_highest_score"),
    ],
)
def test_selected_candidate_relationship(
    tmp_path: Path,
    scores: list[int],
    selected_index: int,
    expected_key: str,
) -> None:
    report = report_for(
        tmp_path,
        (
            "session.json",
            [candidate(index + 1, value) for index, value in enumerate(scores)],
            True,
            selected_index,
        ),
    )
    observation = report["selection_observation"]
    assert observation[expected_key] == 1
    assert observation["selected_candidate_count"] == 1
    expected_agreement = (
        0 if expected_key.endswith("not_have_highest_score") else 1
    )
    assert observation["sessions_where_selected_matched_highest_score"] == (
        expected_agreement
    )
    assert observation["selected_highest_agreement_rate"] == expected_agreement


def test_selected_comparison_unavailable_without_scored_selection(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, None)], True, 1),
    )
    assert report["selection_observation"][
        "sessions_where_comparison_not_possible"
    ] == 1


def test_breakdown_analysis_includes_known_and_unknown_items(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(1, 80),
                candidate(
                    2,
                    90,
                    breakdown={
                        "base": {"points": 50, "reason": "Base"},
                        "future_item": {"points": 7.5, "reason": "Future"},
                    },
                ),
            ],
            True,
            1,
        ),
    )
    analysis = report["breakdown_analysis"]
    assert analysis["base"]["appearance_count"] == 2
    assert analysis["base"]["average_points"] == 50
    assert analysis["future_item"]["points_frequency"] == {"7.5": 1}
    assert analysis["future_item"]["missing_count"] == 1
    assert analysis["base"]["points_variance"] == 0


def test_component_points_variance_is_reported_per_version(
    tmp_path: Path,
) -> None:
    report = report_for(
        tmp_path,
        (
            "v2.session.json",
            [
                candidate(
                    1,
                    90,
                    score_version="2.0",
                    breakdown={
                        "geometry_plausibility": {
                            "points": 10,
                            "max_points": 20,
                        }
                    },
                ),
                candidate(
                    2,
                    100,
                    score_version="2.0",
                    breakdown={
                        "geometry_plausibility": {
                            "points": 20,
                            "max_points": 20,
                        }
                    },
                ),
            ],
            True,
            2,
        ),
    )
    component = report["analysis_by_score_version"]["2.0"][
        "breakdown_analysis"
    ]["geometry_plausibility"]
    assert component["points_frequency"] == {"10": 1, "20": 1}
    assert component["average_points"] == 15
    assert component["points_variance"] == 25
    assert component["points_standard_deviation"] == 5


def test_version_partition_handles_mixed_score_and_metrics_statuses(
    tmp_path: Path,
) -> None:
    report = report_for(
        tmp_path,
        (
            "mixed-status.session.json",
            [
                candidate(
                    1,
                    100,
                    score_version="2.0",
                    score_status="COMPLETE",
                    metrics_status="COMPLETE",
                ),
                candidate(
                    2,
                    65,
                    score_version="2.0",
                    score_status="PARTIAL",
                    metrics_status="PARTIAL",
                ),
                candidate(
                    3,
                    None,
                    score_version="2.0",
                    score_status="NOT_CALCULATED",
                    metrics_status="NOT_CALCULATED",
                    validation="INVALID",
                ),
            ],
            True,
            1,
        ),
    )
    partition = report["analysis_by_score_version"]["2.0"]
    assert partition["status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
        "NOT_CALCULATED": 1,
        "UNKNOWN": 0,
    }
    assert partition["metrics_status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
        "NOT_CALCULATED": 1,
        "UNKNOWN": 0,
    }


def test_opening_quality_analysis_groups_distribution_and_collision(
    tmp_path: Path,
) -> None:
    first = {
        "opening_quality_metrics_schema_version": "1.0",
        "calculation_status": "COMPLETE",
        "distribution": {
            "maximum_wall_concentration_ratio": 0.75,
            "normalized_shannon_entropy": 0.41,
            "gini_coefficient": 0.625,
        },
        "collision": {
            "exact_duplicate_pair_count": 1,
            "overlapping_pair_count": 2,
            "total_overlap_area": 1000.0,
        },
        "missing_fields": [],
        "warnings": [
            {
                "code": "EXACT_DUPLICATE_OPENINGS_DETECTED",
                "message": "duplicate",
            }
        ],
    }
    second = {
        "opening_quality_metrics_schema_version": "1.0",
        "calculation_status": "PARTIAL",
        "distribution": {
            "maximum_wall_concentration_ratio": 0.5,
            "normalized_shannon_entropy": 0.8,
            "gini_coefficient": 0.25,
        },
        "collision": {
            "exact_duplicate_pair_count": 0,
            "overlapping_pair_count": 0,
            "total_overlap_area": 0.0,
        },
        "missing_fields": ["$.building.openings[1].wall"],
        "warnings": [],
    }
    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(1, 90, opening_quality=first),
                candidate(2, 80, opening_quality=second),
            ],
            True,
            1,
        ),
    )
    analysis = report["opening_quality_analysis"]

    assert analysis["candidates_with_opening_quality_metrics"] == 2
    assert analysis["calculation_status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
    }
    assert analysis["schema_version_distribution"] == {"1.0": 2}
    assert analysis["collision_totals"] == {
        "exact_duplicate_pair_count": 1,
        "overlapping_pair_count": 2,
        "total_overlap_area": 1000.0,
    }
    assert analysis["candidates_with_exact_duplicates"] == 1
    assert analysis["candidates_with_overlaps"] == 1
    assert analysis["collision_calculable_candidate_count"] == 2
    assert analysis["collision_detection_rate"] == pytest.approx(1 / 2)
    assert analysis["collision_detection_rate_among_calculable"] == (
        pytest.approx(1 / 2)
    )
    assert analysis["collision_calculable_candidate_rate"] == 1
    assert analysis["collision_severity_candidate_counts"] == {
        "affected_candidate_count": 1,
        "calculable_candidate_count": 2,
        "zero_collision_candidate_count": 1,
    }
    assert analysis["duplicate_detection_rate_among_calculable"] == (
        pytest.approx(1 / 2)
    )
    assert analysis["overlap_detection_rate_among_calculable"] == (
        pytest.approx(1 / 2)
    )
    assert analysis["calculation_status_rates"] == {
        "COMPLETE": pytest.approx(1 / 2),
        "PARTIAL": pytest.approx(1 / 2),
    }
    severity = analysis["collision_severity_statistics"][
        "overlapping_pair_count"
    ]
    assert severity["zero_count"] == 1
    assert severity["nonzero_count"] == 1
    assert severity["p25"] == pytest.approx(0.5)
    assert severity["p75"] == pytest.approx(1.5)
    assert severity["p90"] == pytest.approx(1.8)
    assert analysis["distribution_statistics"][
        "maximum_wall_concentration_ratio"
    ]["mean"] == pytest.approx(0.625)
    assert analysis["warning_code_frequency"] == {
        "EXACT_DUPLICATE_OPENINGS_DETECTED": 1
    }
    assert analysis["missing_field_frequency"] == {
        "$.building.openings[1].wall": 1
    }
    assert len(report["opening_quality_by_session"]) == 1
    assert report["opening_quality_by_session"][0]["source_file"] == "session.json"
    assert report["opening_quality_by_session"][0]["analysis"][
        "collision_totals"
    ]["overlapping_pair_count"] == 2
    assert "Opening quality:" in print_analysis_summary(report)


def test_collision_rates_separate_all_and_calculable_denominators(
    tmp_path: Path,
) -> None:
    def opening_metrics(
        status: str,
        duplicates: int | None,
        overlaps: int | None,
    ) -> dict:
        return {
            "opening_quality_metrics_schema_version": "1.0",
            "calculation_status": status,
            "distribution": {},
            "collision": {
                "exact_duplicate_pair_count": duplicates,
                "overlapping_pair_count": overlaps,
                "total_overlap_area": None,
                "maximum_overlap_ratio": None,
            },
            "missing_fields": [],
            "warnings": [],
        }

    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(
                    1,
                    90,
                    opening_quality=opening_metrics("COMPLETE", 1, 0),
                ),
                candidate(
                    2,
                    80,
                    opening_quality=opening_metrics("COMPLETE", 0, 0),
                ),
                candidate(
                    3,
                    70,
                    opening_quality=opening_metrics(
                        "NOT_CALCULATED", None, None
                    ),
                ),
            ],
            True,
            1,
        ),
    )
    analysis = report["opening_quality_analysis"]

    assert analysis["collision_detection_rate"] == pytest.approx(1 / 3)
    assert analysis["collision_calculable_candidate_count"] == 2
    assert analysis["collision_detection_rate_among_calculable"] == (
        pytest.approx(1 / 2)
    )


def test_collision_rate_excludes_absent_and_malformed_values(
    tmp_path: Path,
) -> None:
    not_calculated = {
        "opening_quality_metrics_schema_version": "1.0",
        "calculation_status": "NOT_CALCULATED",
        "distribution": {},
        "collision": {
            "exact_duplicate_pair_count": None,
            "overlapping_pair_count": None,
        },
        "missing_fields": [],
        "warnings": [],
    }
    malformed = {
        "opening_quality_metrics_schema_version": "1.0",
        "calculation_status": "UNKNOWN",
        "distribution": {},
        "collision": {
            "exact_duplicate_pair_count": "invalid",
            "overlapping_pair_count": float("inf"),
        },
        "missing_fields": [],
        "warnings": [],
    }
    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(1, 90, opening_quality=not_calculated),
                candidate(2, 80, opening_quality=malformed),
                candidate(3, 70),
            ],
            True,
            1,
        ),
    )
    analysis = report["opening_quality_analysis"]

    assert "collision_detection_rate" in analysis
    assert analysis["collision_detection_rate"] == 0
    assert analysis["collision_calculable_candidate_count"] == 0
    assert analysis["collision_detection_rate_among_calculable"] is None
    assert analysis["duplicate_detection_rate_among_calculable"] is None
    assert analysis["overlap_detection_rate_among_calculable"] is None


def test_calculation_status_rates_use_explicit_denominators(
    tmp_path: Path,
) -> None:
    def metrics(status: str) -> dict:
        return {
            "opening_quality_metrics_schema_version": "1.0",
            "calculation_status": status,
            "distribution": {"calculation_status": status},
            "collision": {
                "calculation_status": status,
                "exact_duplicate_pair_count": (
                    0 if status == "COMPLETE" else None
                ),
                "overlapping_pair_count": (
                    0 if status == "COMPLETE" else None
                ),
                "total_overlap_area": (
                    0 if status == "COMPLETE" else None
                ),
                "maximum_overlap_ratio": (
                    0 if status == "COMPLETE" else None
                ),
            },
            "missing_fields": [],
            "warnings": [],
        }

    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(1, 90, opening_quality=metrics("COMPLETE")),
                candidate(
                    2,
                    None,
                    opening_quality=metrics("NOT_CALCULATED"),
                ),
                candidate(3, None),
            ],
            True,
            1,
        ),
    )
    analysis = report["opening_quality_analysis"]

    assert analysis["total_candidate_records"] == 3
    assert analysis["candidates_with_opening_quality_metrics"] == 2
    assert analysis["calculation_status_distribution"] == {
        "COMPLETE": 1,
        "NOT_CALCULATED": 1,
        "UNAVAILABLE": 1,
    }
    assert analysis["calculation_status_rates"] == {
        "COMPLETE": pytest.approx(1 / 3),
        "NOT_CALCULATED": pytest.approx(1 / 3),
        "UNAVAILABLE": pytest.approx(1 / 3),
    }
    assert sum(analysis["calculation_status_rates"].values()) == pytest.approx(
        1
    )
    assert analysis["calculation_status_rates_among_available"] == {
        "COMPLETE": pytest.approx(1 / 2),
        "NOT_CALCULATED": pytest.approx(1 / 2),
    }
    assert sum(
        analysis["calculation_status_rates_among_available"].values()
    ) == pytest.approx(1)
    assert analysis["malformed_opening_metric_record_count"] == 0


def test_calculation_status_rates_are_null_for_empty_records() -> None:
    analysis = analyze_opening_quality([])

    assert analysis["total_candidate_records"] == 0
    assert analysis["calculation_status_distribution"] == {}
    assert analysis["calculation_status_rates"] is None
    assert analysis["calculation_status_rates_among_available"] is None


def test_all_unavailable_records_have_no_available_status_rates() -> None:
    analysis = analyze_opening_quality(
        [
            {"opening_quality_metrics": {}},
            {"opening_quality_metrics": {}},
        ]
    )

    assert analysis["calculation_status_distribution"] == {
        "UNAVAILABLE": 2
    }
    assert analysis["calculation_status_rates"] == {"UNAVAILABLE": 1}
    assert analysis["calculation_status_rates_among_available"] is None
    assert analysis["malformed_opening_metric_record_count"] == 0


def test_collision_percentiles_are_deterministic_linear_interpolation(
    tmp_path: Path,
) -> None:
    def metrics(overlap_area: float) -> dict:
        return {
            "opening_quality_metrics_schema_version": "1.0",
            "calculation_status": "COMPLETE",
            "distribution": {"calculation_status": "COMPLETE"},
            "collision": {
                "calculation_status": "COMPLETE",
                "exact_duplicate_pair_count": 0,
                "overlapping_pair_count": int(overlap_area > 0),
                "total_overlap_area": overlap_area,
                "maximum_overlap_ratio": overlap_area / 100,
            },
            "missing_fields": [],
            "warnings": [],
        }

    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(index, 80, opening_quality=metrics(value))
                for index, value in enumerate((0.0, 10.0, 20.0, 30.0), 1)
            ],
            True,
            1,
        ),
    )
    stats = report["opening_quality_analysis"][
        "collision_severity_statistics"
    ]["total_overlap_area"]

    assert stats["p25"] == pytest.approx(7.5)
    assert stats["p75"] == pytest.approx(22.5)
    assert stats["p90"] == pytest.approx(27.0)
    assert report["reproducibility_metadata"]["percentile_method"].startswith(
        "linear interpolation"
    )


def test_opening_quality_statistics_session_model_and_prompt_groups(
    tmp_path: Path,
) -> None:
    def opening_metrics(
        concentration: float | None,
        duplicates: int,
        overlaps: int,
        *,
        version: str = "1.0",
    ) -> dict:
        return {
            "opening_quality_metrics_schema_version": version,
            "calculation_status": "COMPLETE",
            "distribution": {
                "maximum_wall_concentration_ratio": concentration,
                "normalized_shannon_entropy": 0.5,
                "gini_coefficient": 0.25,
            },
            "collision": {
                "exact_duplicate_pair_count": duplicates,
                "overlapping_pair_count": overlaps,
                "total_overlap_area": 100.0 if overlaps else 0.0,
                "maximum_overlap_ratio": 0.25 if overlaps else 0.0,
            },
            "missing_fields": [],
            "warnings": (
                [{"code": "COLLISION", "message": "fixture"}]
                if duplicates or overlaps
                else []
            ),
        }

    first_path = tmp_path / "model-a-prompt-1.json"
    second_path = tmp_path / "model-b-prompt-2.json"
    write_document(
        first_path,
        [
            candidate(1, 90, opening_quality=opening_metrics(0.5, 0, 0)),
            candidate(2, 80, opening_quality=opening_metrics(1.0, 1, 1)),
        ],
        model_id="model-a",
        prompt_id="prompt-1",
    )
    write_document(
        second_path,
        [
            candidate(
                1,
                70,
                opening_quality=opening_metrics(None, 0, 0, version="2.0"),
            )
        ],
        model_id="model-b",
        prompt_id="prompt-2",
    )
    report = build_analysis_report(
        [first_path, second_path],
        generated_at="2026-07-27T00:00:00Z",
        cwd=tmp_path,
    )
    stats = report["opening_quality_analysis"]["metric_statistics"][
        "maximum_wall_concentration_ratio"
    ]

    assert stats["count"] == 2
    assert stats["median"] == pytest.approx(0.75)
    assert stats["population_variance"] == pytest.approx(0.0625)
    assert stats["population_standard_deviation"] == pytest.approx(0.25)
    assert stats["unique_value_count"] == 2
    assert stats["null_count"] == 1
    assert report["opening_quality_analysis"]["collision_detection_rate"] == (
        pytest.approx(1 / 3)
    )
    assert report["opening_quality_analysis"][
        "collision_calculable_candidate_count"
    ] == 3
    assert report["opening_quality_analysis"][
        "collision_detection_rate_among_calculable"
    ] == pytest.approx(1 / 3)
    assert report["opening_quality_analysis"]["warning_candidate_rate"] == (
        pytest.approx(1 / 3)
    )
    assert report["model_distribution"] == {"model-a": 2, "model-b": 1}
    assert report["prompt_distribution"] == {"prompt-1": 2, "prompt-2": 1}
    assert report["opening_quality_by_model"]["model-a"]["candidate_count"] == 2
    variation = report["opening_quality_session_variation"]
    assert variation["session_count"] == 2
    assert variation["sessions_with_metric_variation"][
        "maximum_wall_concentration_ratio"
    ] == 1
    assert variation["comparable_session_count"] == 1
    assert variation["sessions_with_any_metric_difference"] == 1
    assert variation["sessions_with_collision_difference"] == 1
    assert variation["sessions_with_distribution_difference"] == 1
    assert variation["difference_session_rate"] == 1
    assert report["opening_quality_by_schema_version"]["1.0"][
        "candidate_count"
    ] == 2
    assert any(
        "Multiple opening quality Metric schema versions" in warning
        for warning in report["analysis_warnings"]
    )


def test_opening_distribution_and_collision_statuses_remain_independent(
    tmp_path: Path,
) -> None:
    def metrics(distribution_status: str, collision_status: str) -> dict:
        return {
            "opening_quality_metrics_schema_version": "1.0",
            "calculation_status": "PARTIAL",
            "distribution": {
                "calculation_status": distribution_status,
                "maximum_wall_concentration_ratio": None,
                "normalized_shannon_entropy": None,
                "gini_coefficient": None,
            },
            "collision": {
                "calculation_status": collision_status,
                "exact_duplicate_pair_count": None,
                "overlapping_pair_count": None,
                "total_overlap_area": None,
                "maximum_overlap_ratio": None,
            },
            "missing_fields": ["fixture"],
            "warnings": [],
        }

    report = report_for(
        tmp_path,
        (
            "session.json",
            [
                candidate(
                    1,
                    90,
                    opening_quality=metrics("COMPLETE", "PARTIAL"),
                ),
                candidate(
                    2,
                    80,
                    opening_quality=metrics("PARTIAL", "COMPLETE"),
                ),
            ],
            True,
            1,
        ),
    )
    analysis = report["opening_quality_analysis"]

    assert analysis["distribution_status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
    }
    assert analysis["collision_status_distribution"] == {
        "COMPLETE": 1,
        "PARTIAL": 1,
    }
    assert analysis["collision_calculable_candidate_count"] == 0


def test_warning_frequency_and_path_sanitization(tmp_path: Path) -> None:
    warning = "Review C:/Users/private/generated/candidate.json before use"
    report = report_for(
        tmp_path,
        (
            "session.json",
            [candidate(1, 80, warnings=[warning]), candidate(2, 90, warnings=[warning])],
            True,
            1,
        ),
    )
    frequencies = report["warning_analysis"]["warning_frequency"]
    assert list(frequencies.values()) == [2]
    assert "C:/Users/private" not in json.dumps(report)
    assert "<local-path>" in next(iter(frequencies))


def test_malformed_candidate_record_is_safe(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", ["bad", candidate(2, True)], True, 2),
    )
    assert report["candidates"] == {"total": 2, "scored": 0, "unscored": 2}
    assert report["warning_analysis"]["malformed_record_count"] >= 2


def test_broken_json_does_not_prevent_other_file_analysis(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    write_document(good, [candidate(1, 100)])
    bad.write_text("{broken", encoding="utf-8")
    report = build_analysis_report(
        [bad, good], generated_at="fixed", cwd=tmp_path
    )
    assert report["inputs"]["successfully_parsed_files"] == 1
    assert report["inputs"]["failed_file_count"] == 1
    assert report["candidates"]["scored"] == 1


def test_main_returns_one_when_all_inputs_fail(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("bad", encoding="utf-8")
    assert main([str(bad)], now=lambda: "fixed") == 1


def test_main_returns_two_for_partial_file_failure(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    write_document(good, [candidate(1, 100)])
    bad.write_text("bad", encoding="utf-8")
    assert main([str(good), str(bad)], now=lambda: "fixed") == 2


def test_main_returns_one_without_inputs() -> None:
    assert main([], now=lambda: "fixed") == 1


def test_null_only_scores_have_empty_distribution_warning(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, None)], True, 1),
    )
    assert report["score_distribution"]["count"] == 0
    assert report["score_distribution"]["mean"] is None
    assert report["score_distribution"]["standard_deviation"] is None
    assert report["concentration"]["score_100_rate"] is None
    assert any("No finite" in warning for warning in report["analysis_warnings"])


def test_integer_and_float_scores_have_stable_json_keys(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, 80), candidate(2, 80.5)], True, 1),
    )
    assert report["score_distribution"]["score_frequency"] == {
        "80": 1,
        "80.5": 1,
    }


@pytest.mark.parametrize("invalid_score", [True, float("nan"), float("inf")])
def test_bool_nan_and_infinity_are_not_scores(
    tmp_path: Path, invalid_score: object
) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, invalid_score)], True, 1),
    )
    assert report["candidates"]["scored"] == 0
    assert report["warning_analysis"]["malformed_record_count"] >= 1


def test_report_does_not_store_absolute_input_or_candidate_paths(tmp_path: Path) -> None:
    external = tmp_path.parent / "external-private-session.json"
    write_document(external, [candidate(1, 100)])
    report = build_analysis_report([external], generated_at="fixed", cwd=tmp_path)
    serialized = json.dumps(report)
    assert str(tmp_path.parent).replace("\\", "/") not in serialized.replace("\\", "/")
    assert "C:/private/user" not in serialized
    assert report["inputs"]["failed_files"] == []


def test_stdout_summary_contains_major_sections(tmp_path: Path) -> None:
    report = report_for(
        tmp_path,
        ("session.json", [candidate(1, 100)], True, 1),
    )
    output = print_analysis_summary(report)
    for text in (
        "Candidate Quality Score Analysis",
        "Input files:",
        "Candidate records:",
        "Minimum:",
        "Standard deviation:",
        "100-point rate:",
        "Sessions analyzed:",
        "All scores equal rate:",
        "Selected candidates:",
        "Selected/highest agreement rate:",
        "Warnings:",
    ):
        assert text in output


def test_output_json_is_written_and_parent_is_created(tmp_path: Path) -> None:
    source = tmp_path / "session.json"
    output = tmp_path / "missing" / "score_analysis.json"
    write_document(source, [candidate(1, 100)])
    assert main(
        [str(source), "--output", str(output)], now=lambda: "fixed"
    ) == 0
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["generated_at"] == "fixed"
    assert saved["score_distribution"]["maximum"] == 100


def test_glob_input_expansion(tmp_path: Path) -> None:
    write_document(tmp_path / "one.summary.json", [candidate(1, 80)], session=False)
    write_document(tmp_path / "two.summary.json", [candidate(1, 90)], session=False)
    assert len(expand_input_paths([str(tmp_path / "*.summary.json")])) == 2


def test_analysis_does_not_modify_input_payload(tmp_path: Path) -> None:
    source = tmp_path / "session.json"
    payload = write_document(source, [candidate(1, 100)])
    before = copy.deepcopy(payload)
    build_analysis_report([source], generated_at="fixed", cwd=tmp_path)
    assert payload == before
    assert json.loads(source.read_text(encoding="utf-8")) == before


def test_possible_duplicates_are_reported_but_retained(tmp_path: Path) -> None:
    shared = candidate(1, 100)
    report = report_for(
        tmp_path,
        ("session.json", [shared], True, 1),
        ("summary.json", [shared], False, 1),
    )
    assert report["candidates"]["total"] == 2
    assert report["inputs"]["duplicate_detection_status"] == (
        "POSSIBLE_DUPLICATES_FOUND"
    )
    assert report["inputs"]["possible_duplicate_candidate_records"] == 1


def test_unknown_repair_value_is_not_assumed_to_be_unrepaired() -> None:
    assert normalize_repair_status({"repair_status": "MAYBE"}) == "UNKNOWN"


def differentiation_metrics(
    *,
    center_variance: object = 0.01,
    gap_variance: object = 0.02,
    width_cv: object = 0.1,
    coverage_variance: object = 0.001,
    overlap_pair_ratio: object = 0.0,
    status: str = "COMPLETE",
) -> dict:
    return {
        "candidate_differentiation_metrics_schema_version": "1.0",
        "calculation_status": status,
        "components": {
            "position": {
                "calculation_status": status,
                "normalized_center_position_variance": center_variance,
                "minimum_edge_clearance_ratio": 0.1,
                "mean_edge_clearance_ratio": 0.2,
                "edge_near_opening_count": 0,
            },
            "spacing": {
                "calculation_status": status,
                "adjacent_gap_mean_mm": 1000,
                "adjacent_gap_variance_mm2": 100,
                "normalized_gap_mean": 0.1,
                "normalized_gap_variance": gap_variance,
                "negative_gap_count": 0,
            },
            "dimensions": {
                "calculation_status": status,
                "width_coefficient_of_variation": width_cv,
                "height_coefficient_of_variation": 0.0,
                "area_coefficient_of_variation": width_cv,
            },
            "vertical_placement": {
                "calculation_status": status,
                "sill_ratio_variance": 0.0,
                "vertical_center_ratio_variance": 0.0,
                "top_overflow_count": 0,
            },
            "wall_coverage": {
                "calculation_status": status,
                "coverage_variance": coverage_variance,
                "coverage_gini": 0.2,
                "covered_wall_ratio": 0.5,
            },
            "collision_normalization": {
                "calculation_status": status,
                "overlap_area_to_total_opening_area_ratio": 0.0,
                "overlap_pair_ratio": overlap_pair_ratio,
                "duplicate_pair_ratio": 0.0,
                "affected_opening_ratio": 0.0,
            },
        },
        "missing_fields": {},
        "warnings": [],
    }


def test_differentiation_analysis_reports_distribution_and_near_zero() -> None:
    raw_records = [
        candidate(1, 90, differentiation_metrics=differentiation_metrics()),
        candidate(
            2,
            90,
            differentiation_metrics=differentiation_metrics(
                center_variance=0.02,
                gap_variance=0.0200001,
                width_cv=0.2,
            ),
        ),
    ]
    records = [
        normalize_candidate_record(
            item,
            source_file="session.json",
            selected_candidate_path=None,
        )
        for item in raw_records
    ]
    analysis = analyze_candidate_differentiation_metrics(records)
    center = analysis["metric_statistics"]["normalized_center_position_variance"]
    assert analysis["schema_version_distribution"] == {"1.0": 2}
    assert analysis["calculation_status_distribution"] == {"COMPLETE": 2}
    assert center["minimum"] == 0.01
    assert center["maximum"] == 0.02
    assert center["unique_value_count"] == 2
    assert center["p25"] == pytest.approx(0.0125)
    assert "normalized_gap_variance" in analysis["near_zero_variance_metrics"]


def test_differentiation_analysis_handles_absent_null_and_malformed() -> None:
    absent = candidate(1, 90)
    null = candidate(2, 90)
    null["candidate_differentiation_metrics"] = None
    malformed = candidate(3, 90)
    malformed["candidate_differentiation_metrics"] = "bad"
    records = [
        normalize_candidate_record(
            item,
            source_file="session.json",
            selected_candidate_path=None,
        )
        for item in (absent, null, malformed)
    ]
    analysis = analyze_candidate_differentiation_metrics(records)
    assert analysis["top_level_availability_distribution"] == {
        "absent": 1,
        "malformed": 1,
        "null": 1,
    }
    assert analysis["calculation_status_distribution"] == {"UNAVAILABLE": 3}
    assert analysis["malformed_record_count"] == 1


def test_differentiation_session_variation_detects_candidate_difference() -> None:
    records = [
        normalize_candidate_record(
            candidate(
                1,
                90,
                differentiation_metrics=differentiation_metrics(center_variance=0.01),
            ),
            source_file="session.json",
            selected_candidate_path=None,
        ),
        normalize_candidate_record(
            candidate(
                2,
                90,
                differentiation_metrics=differentiation_metrics(center_variance=0.03),
            ),
            source_file="session.json",
            selected_candidate_path=None,
        ),
    ]
    analysis = analyze_differentiation_session_variation(
        [
            {
                "source_file": "session.json",
                "model_id": "local-model",
                "prompt_id": "p1",
                "session_analyzable": True,
                "records": records,
            }
        ]
    )
    assert analysis["comparable_session_count"] == 1
    assert analysis["sessions_with_any_difference"] == 1
    assert analysis["difference_session_rate"] == 1
    assert analysis["sessions"][0]["unique_value_counts"][
        "normalized_center_position_variance"
    ] == 2


def policy3_metrics(
    *,
    perimeter: object = 40_000.0,
    perimeter_area_ratio: object = 0.0004,
    compactness: object = 0.7853981633974483,
    aspect_deviation: object = 0.0,
    opening_completeness: object = 1.0,
    wall_coverage: object = 1.0,
    level_coverage: object = 1.0,
    status: str = "COMPLETE",
    version: str = "2.0",
) -> dict:
    return {
        "candidate_quality_metrics_schema_version": version,
        "geometry_quality_metrics_schema_version": "1.0",
        "footprint_quality_metrics_schema_version": "1.0",
        "calculation_status": status,
        "footprint": {
            "footprint_perimeter_mm": perimeter,
            "perimeter_to_area_ratio_per_mm": perimeter_area_ratio,
            "normalized_compactness": compactness,
            "footprint_aspect_deviation": aspect_deviation,
        },
        "opening_assignment": {
            "opening_geometry_completeness_ratio": opening_completeness,
            "wall_assignment_coverage_ratio": wall_coverage,
            "level_reference_coverage_ratio": level_coverage,
        },
        "missing_fields": [],
        "warnings": [],
    }


def test_policy3_metric_analysis_distinguishes_absent_null_and_malformed() -> None:
    complete = candidate(
        1,
        90,
        candidate_quality=policy3_metrics(),
    )
    null_metric = candidate(
        2,
        90,
        candidate_quality=policy3_metrics(perimeter=None),
    )
    malformed_metric = candidate(
        3,
        90,
        candidate_quality=policy3_metrics(perimeter=True),
    )
    absent = candidate(4, 90)
    null_group = candidate(5, 90)
    null_group["candidate_quality_metrics"] = None
    malformed_group = candidate(6, 90)
    malformed_group["candidate_quality_metrics"] = "invalid"
    normalized = [
        normalize_candidate_record(
            item,
            source_file="fixture.json",
            selected_candidate_path=None,
        )
        for item in (
            complete,
            null_metric,
            malformed_metric,
            absent,
            null_group,
            malformed_group,
        )
    ]
    analysis = analyze_candidate_quality_metrics(normalized)
    perimeter = analysis["metric_statistics"]["footprint_perimeter_mm"]
    assert analysis["total_candidate_records"] == 6
    assert analysis["candidates_with_candidate_quality_metrics"] == 3
    assert analysis["calculation_status_distribution"] == {
        "COMPLETE": 3,
        "UNAVAILABLE": 3,
    }
    assert analysis["top_level_availability_distribution"] == {
        "absent": 1,
        "available": 3,
        "malformed": 1,
        "null": 1,
    }
    assert perimeter["count"] == 1
    assert perimeter["null_count"] == 1
    assert perimeter["absent_count"] == 3
    assert analysis["malformed_candidate_quality_metric_record_count"] == 2


def test_policy3_metric_report_groups_schema_session_model_and_prompt(
    tmp_path: Path,
) -> None:
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    write_document(
        first,
        [
            candidate(
                1,
                90,
                candidate_quality=policy3_metrics(compactness=0.7),
                quality_metrics={"aspect_ratio": 1.0, "footprint_area": 100.0},
            ),
            candidate(
                2,
                90,
                candidate_quality=policy3_metrics(compactness=0.6),
                quality_metrics={"aspect_ratio": 2.0, "footprint_area": 200.0},
            ),
        ],
        model_id="model-a",
        prompt_id="prompt-a",
    )
    write_document(
        second,
        [
            candidate(
                1,
                90,
                candidate_quality=policy3_metrics(
                    compactness=0.5,
                    version="3.0",
                ),
                quality_metrics={"aspect_ratio": 3.0, "footprint_area": 300.0},
            )
        ],
        model_id="model-b",
        prompt_id="prompt-b",
    )
    report = build_analysis_report(
        [first, second],
        generated_at="fixed",
        cwd=tmp_path,
    )
    analysis = report["candidate_quality_metrics_analysis"]
    assert analysis["metric_statistics"]["normalized_compactness"][
        "unique_value_count"
    ] == 3
    assert report["candidate_quality_metrics_session_variation"][
        "sessions_with_any_metric_difference"
    ] == 1
    assert report["candidate_quality_metrics_session_variation"][
        "all_candidates_equal_session_rate"
    ] == 0
    assert len(report["candidate_quality_metrics_by_session"]) == 2
    assert set(report["candidate_quality_metrics_by_model"]) == {
        "model-a",
        "model-b",
    }
    assert set(report["candidate_quality_metrics_by_prompt"]) == {
        "prompt-a",
        "prompt-b",
    }
    assert set(report["candidate_quality_metrics_by_schema_version"]) == {
        "2.0",
        "3.0",
    }
    assert any(
        "candidate quality Metric schema versions" in warning
        for warning in report["analysis_warnings"]
    )
    assert report["reproducibility_metadata"][
        "candidate_quality_metrics_recalculated"
    ] is False


def test_policy3_metric_analysis_reports_constant_and_zero_variance() -> None:
    normalized = [
        normalize_candidate_record(
            candidate(
                index,
                100,
                candidate_quality=policy3_metrics(
                    perimeter=40_000.0,
                    compactness=0.75 if index == 1 else 0.5,
                ),
            ),
            source_file="fixture.json",
            selected_candidate_path=None,
        )
        for index in (1, 2)
    ]
    analysis = analyze_candidate_quality_metrics(normalized)
    assert "footprint_perimeter_mm" in analysis["constant_metrics"]
    assert "footprint_perimeter_mm" in analysis["zero_variance_metrics"]
    assert "normalized_compactness" not in analysis["constant_metrics"]


def test_policy3_correlations_are_diagnostic_and_safe_for_zero_variance(
    tmp_path: Path,
) -> None:
    path = tmp_path / "session.json"
    write_document(
        path,
        [
            candidate(
                1,
                90,
                candidate_quality=policy3_metrics(compactness=0.8),
                quality_metrics={"aspect_ratio": 1.0, "footprint_area": 100.0},
            ),
            candidate(
                2,
                90,
                candidate_quality=policy3_metrics(compactness=0.6),
                quality_metrics={"aspect_ratio": 2.0, "footprint_area": 100.0},
            ),
        ],
    )
    correlations = build_analysis_report(
        [path], generated_at="fixed", cwd=tmp_path
    )["candidate_quality_metrics_correlations"]
    aspect = correlations["aspect_ratio_vs_normalized_compactness"]
    area = correlations["footprint_area_vs_perimeter_to_area_ratio"]
    assert aspect["status"] == "CALCULATED"
    assert aspect["purpose"] == "DIAGNOSTIC_ONLY"
    assert area["status"] == "NOT_CALCULATED"
    assert area["pearson_correlation"] is None


def test_analysis_does_not_change_selection_or_scoring_functions() -> None:
    candidates = [
        {
            "candidate_index": 1,
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "quality_score": 80,
        },
        {
            "candidate_index": 2,
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "quality_score": 100,
        },
    ]
    selected, _reason = select_best_candidate(candidates)
    assert selected is candidates[0]
    assert calculate_quality_score(
        {
            "footprint_area": 1,
            "aspect_ratio": 1,
            "has_door": True,
            "has_window": True,
            "opening_to_wall_area_ratio": 0.2,
        },
        "VALID",
        "NOT_NEEDED",
    )["quality_score"] == 100


def test_analyzer_has_no_network_or_dangerous_execution() -> None:
    source = ANALYZER.read_text(encoding="utf-8").lower()
    for token in (
        "urlopen",
        "requests",
        "httpx",
        "socket",
        "subprocess",
        "eval(",
        "exec(",
        "system(",
        "spawn(",
        "importlib",
    ):
        assert token not in source
