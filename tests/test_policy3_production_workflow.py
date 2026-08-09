from __future__ import annotations

import json
from pathlib import Path

from tools.analyze_candidate_scores import build_analysis_report
from tools.candidate_quality_score_v3 import calculate_quality_score_v3
from tools.generate_candidates_with_lmstudio import (
    _add_quality_score,
    build_parser,
    build_candidate_summary,
    select_best_candidate,
)
from tools.reevaluate_policy3_scores import reevaluate


ROOT = Path(__file__).resolve().parents[1]


def metrics(value: float = 0.0) -> dict:
    return {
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


def record(index: int, value: float, *, selected: bool = False) -> dict:
    item = {
        "candidate_index": index,
        "json_path": f"candidate_{index:02d}.json",
        "final_validation_status": "VALID",
        "repair_status": "NOT_NEEDED",
        "quality_metrics_status": "COMPLETE",
        "selected": selected,
        **metrics(value),
    }
    item.update(
        calculate_quality_score_v3(
            final_validation_status="VALID", **metrics(value)
        )
    )
    return item


def test_new_score_default_path_scores_each_candidate_independently() -> None:
    first = {"final_validation_status": "VALID", **metrics(0.0)}
    second = {"final_validation_status": "VALID", **metrics(0.2)}
    _add_quality_score(first, score_policy="v3")
    _add_quality_score(second, score_policy="v3")
    assert first["quality_score_version"] == "3.0"
    assert second["quality_score_version"] == "3.0"
    assert first["score_total"] > second["score_total"]


def test_generation_cli_keeps_v2_default_and_requires_explicit_v3() -> None:
    parser = build_parser()
    assert parser.parse_args(["fixture"]).score_policy == "v2"
    assert (
        parser.parse_args(["fixture", "--score-policy", "v3"]).score_policy
        == "v3"
    )


def test_score_dispatcher_keeps_v2_as_production_default() -> None:
    item = {
        "final_validation_status": "VALID",
        "repair_status": "NOT_NEEDED",
        "quality_metrics_status": "COMPLETE",
        "quality_metrics": {
            "footprint_area": 48_000_000.0,
            "aspect_ratio": 1.5,
            "has_door": True,
            "has_window": True,
            "opening_to_wall_area_ratio": 0.2,
            "repaired": False,
        },
    }
    _add_quality_score(item)
    assert item["quality_score_version"] == "2.0"
    assert "score_policy_status" not in item


def test_summary_observes_highest_without_using_it_for_selection() -> None:
    selected = record(1, 0.2, selected=True)
    highest = record(2, 0.0)
    session = {
        "candidate_count": 2,
        "candidates": [selected, highest],
        "selected_candidate": selected["json_path"],
    }
    summary = build_candidate_summary(session)
    observation = summary["score_selection_observation"]
    assert summary["candidates"][0]["score_policy_status"] == "SHADOW"
    assert summary["candidates"][0]["selection_eligible"] is False
    assert summary["candidates"][0]["ranking_eligible"] is False
    assert observation["selected_candidate_index"] == 1
    assert observation["highest_score_candidate_indexes"] == [2]
    assert observation["selected_is_highest_score"] is False
    assert observation["quality_score_used_for_selection"] == "no"


def test_score_changes_and_ties_never_change_deterministic_selection() -> None:
    candidates = [record(1, 0.2), record(2, 0.0)]
    selected, _ = select_best_candidate(candidates)
    assert selected["candidate_index"] == 1
    candidates[0]["score_total"] = candidates[1]["score_total"]
    selected_after_tie, _ = select_best_candidate(candidates)
    assert selected_after_tie["candidate_index"] == 1
    candidates[0]["score_total"] = 0
    candidates[1]["score_total"] = 100
    selected_after_change, _ = select_best_candidate(candidates)
    assert selected_after_change["candidate_index"] == 1


def test_shadow_score_does_not_add_production_ranking_module() -> None:
    assert not (ROOT / "tools" / "candidate_ranking.py").exists()


def test_analysis_09_reads_mixed_v2_v3_and_reports_policy3(tmp_path: Path) -> None:
    v2 = {
        "candidate_index": 1,
        "json_path": "v2.json",
        "final_validation_status": "VALID",
        "repair_status": "NOT_NEEDED",
        "quality_metrics_status": "COMPLETE",
        "quality_score": 100,
        "quality_score_status": "COMPLETE",
        "quality_score_version": "2.0",
        "quality_score_breakdown": {},
        "quality_score_warnings": [],
        "scoring_policy_version": "2.0",
    }
    v3 = record(2, 0.1)
    path = tmp_path / "mixed.session.json"
    path.write_text(
        json.dumps(
            {
                "model_id": "fixture-model",
                "prompt_id": "fixture-prompt",
                "candidate_count": 2,
                "selected_candidate": "v2.json",
                "candidates": [v2, v3],
            }
        ),
        encoding="utf-8",
    )
    report = build_analysis_report([path], cwd=tmp_path)
    assert report["analysis_version"] == "0.9"
    assert report["score_version_distribution"] == {"2.0": 1, "3.0": 1}
    policy3 = report["policy3_score_analysis"]
    assert policy3["candidate_count"] == 1
    assert policy3["scored_candidate_count"] == 1
    assert policy3["score_policy_status_distribution"] == {"SHADOW": 1}
    assert policy3["selected_vs_highest"]["quality_score_used_for_selection"] is False


def test_offline_reevaluation_does_not_rewrite_saved_session(tmp_path: Path) -> None:
    candidates = []
    for index, value in ((1, 0.0), (2, 0.2)):
        item = {
            "candidate_index": index,
            "json_path": f"candidate_{index}.json",
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "quality_metrics_status": "COMPLETE",
            "quality_score": 100,
            "quality_score_version": "2.0",
            "quality_score_status": "COMPLETE",
            **metrics(value),
        }
        candidates.append(item)
    payload = {
        "model_id": "fixture-model",
        "prompt_id": "fixture-prompt",
        "candidate_count": 2,
        "selected_candidate": "candidate_1.json",
        "generation_metadata": {"generation_condition_id": "baseline"},
        "candidates": candidates,
    }
    path = tmp_path / "saved.session.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    before = path.read_bytes()
    report = reevaluate([path], generated_at="2026-08-09T00:00:00Z")
    assert path.read_bytes() == before
    assert report["saved_json_rewritten"] is False
    assert report["candidate_count"] == 2
    assert report["v2_vs_v3_comparison"]["paired_candidate_count"] == 2
    assert report["v2_vs_v3_comparison"]["v2_all_candidates_equal_rate"] == 1
    assert report["v2_vs_v3_comparison"]["v3_all_candidates_equal_rate"] == 0
