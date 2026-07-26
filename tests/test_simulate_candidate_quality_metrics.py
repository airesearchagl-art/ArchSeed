from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest

from tools.simulate_candidate_quality_metrics import (
    LENGTH_TOLERANCE_MM,
    build_report,
    calculate_prototype_metrics,
    summarize_results,
)


ROOT = Path(__file__).resolve().parents[1]


def base_candidate() -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "units": "mm",
        "project": {"name": "Anonymous Fixture"},
        "building": {
            "footprint": {"width": 10_000, "depth": 8_000},
            "levels": [{"name": "Level 1", "height": 3_000}],
            "slabThickness": 180,
            "openings": [],
        },
    }


def opening(
    *,
    opening_type: str = "window",
    wall: str = "south",
    level: str | int = "Level 1",
    offset: float = 1_000,
    width: float = 1_200,
    height: float = 1_200,
    sill: float | None = 900,
) -> dict:
    result = {
        "type": opening_type,
        "level": level,
        "wall": wall,
        "offset_mm": offset,
        "width_mm": width,
        "height_mm": height,
    }
    if sill is not None:
        result["sill_height_mm"] = sill
    return result


def result_for(*openings: dict, width: float = 10_000, depth: float = 8_000):
    candidate = base_candidate()
    candidate["building"]["footprint"] = {"width": width, "depth": depth}
    candidate["building"]["openings"] = list(openings)
    return calculate_prototype_metrics(candidate)


def test_same_input_produces_same_json_serializable_result() -> None:
    candidate = base_candidate()
    candidate["building"]["openings"] = [opening()]
    original = copy.deepcopy(candidate)
    first = calculate_prototype_metrics(candidate)
    second = calculate_prototype_metrics(candidate)
    assert first == second
    assert candidate == original
    json.dumps(first, allow_nan=False)


def test_empty_openings_are_complete_without_inferred_distribution() -> None:
    result = result_for()
    distribution = result["metrics"]["opening_distribution"]
    assert distribution["status"] == "COMPLETE"
    assert distribution["opening_count"] == 0
    assert distribution["maximum_wall_concentration_ratio"] is None
    assert distribution["normalized_shannon_entropy"] is None


def test_single_opening_is_observed_without_calling_it_good_or_bad() -> None:
    distribution = result_for(opening())["metrics"]["opening_distribution"]
    assert distribution["maximum_wall_concentration_ratio"] == 1
    assert distribution["normalized_shannon_entropy"] == 0
    assert distribution["gini_coefficient"] == pytest.approx(0.75)


def test_distributed_and_concentrated_openings_are_distinguishable() -> None:
    distributed = result_for(
        opening(wall="north", offset=500),
        opening(wall="south", offset=2_000),
        opening(wall="east", offset=3_000),
        opening(wall="west", offset=4_000),
    )["metrics"]["opening_distribution"]
    concentrated = result_for(
        opening(offset=500),
        opening(offset=2_000),
        opening(offset=3_500),
        opening(offset=5_000),
    )["metrics"]["opening_distribution"]
    assert distributed["maximum_wall_concentration_ratio"] == pytest.approx(0.25)
    assert concentrated["maximum_wall_concentration_ratio"] == 1
    assert distributed["normalized_shannon_entropy"] > concentrated[
        "normalized_shannon_entropy"
    ]


def test_wall_length_normalization_uses_available_wall_length() -> None:
    distribution = result_for(
        opening(wall="north"),
        opening(wall="east"),
        width=10_000,
        depth=5_000,
    )["metrics"]["opening_distribution"]
    assert distribution["wall_count_density_per_mm"]["north"] == pytest.approx(
        1 / 10_000
    )
    assert distribution["wall_count_density_per_mm"]["east"] == pytest.approx(
        1 / 5_000
    )


def test_exact_duplicate_pair_is_counted_once() -> None:
    item = opening()
    collisions = result_for(item, copy.deepcopy(item))["metrics"][
        "opening_collisions"
    ]
    assert collisions["exact_duplicate_pair_count"] == 1
    assert collisions["intersecting_pair_count"] == 1
    assert collisions["overlap_pair_count_excluding_duplicates"] == 0


def test_three_duplicates_do_not_double_count_ordered_pairs() -> None:
    item = opening()
    collisions = result_for(item, copy.deepcopy(item), copy.deepcopy(item))[
        "metrics"
    ]["opening_collisions"]
    assert collisions["exact_duplicate_pair_count"] == 3
    assert collisions["intersecting_pair_count"] == 3


def test_partial_overlap_uses_wall_local_rectangles() -> None:
    collisions = result_for(
        opening(offset=1_000, width=2_000),
        opening(offset=2_000, width=2_000),
    )["metrics"]["opening_collisions"]
    assert collisions["exact_duplicate_pair_count"] == 0
    assert collisions["overlap_pair_count_excluding_duplicates"] == 1
    assert collisions["total_overlap_area_mm2"] == pytest.approx(1_200_000)
    assert collisions["maximum_pair_overlap_ratio"] == pytest.approx(0.5)


def test_different_walls_and_levels_do_not_overlap() -> None:
    candidate = base_candidate()
    candidate["building"]["levels"].append({"name": "Level 2", "height": 3_000})
    candidate["building"]["openings"] = [
        opening(wall="north", level=0),
        opening(wall="south", level=0),
        opening(wall="north", level=1),
    ]
    collisions = calculate_prototype_metrics(candidate)["metrics"][
        "opening_collisions"
    ]
    assert collisions["intersecting_pair_count"] == 0


def test_duplicate_tolerance_boundary_is_explicit() -> None:
    inside = opening(offset=1_000)
    near = opening(offset=1_000 + LENGTH_TOLERANCE_MM)
    outside = opening(offset=1_000 + LENGTH_TOLERANCE_MM * 1.01)
    assert result_for(inside, near)["metrics"]["opening_collisions"][
        "exact_duplicate_pair_count"
    ] == 1
    assert result_for(inside, outside)["metrics"]["opening_collisions"][
        "exact_duplicate_pair_count"
    ] == 0


def test_bounds_distinguish_inside_slight_and_large_overflow() -> None:
    inside = result_for(opening(offset=8_800, width=1_200))["metrics"][
        "opening_bounds"
    ]
    slight = result_for(
        opening(offset=8_800 + LENGTH_TOLERANCE_MM * 2, width=1_200)
    )["metrics"]["opening_bounds"]
    large = result_for(opening(offset=10_000, width=1_200))["metrics"][
        "opening_bounds"
    ]
    assert inside["within_bounds_count"] == 1
    assert slight["out_of_bounds_count"] == 1
    assert slight["maximum_overflow_mm"] < large["maximum_overflow_mm"]


def test_vertical_wall_bounds_use_clear_height() -> None:
    result = result_for(opening(height=2_000, sill=1_000))
    bounds = result["metrics"]["opening_bounds"]
    assert bounds["out_of_bounds_count"] == 1
    assert bounds["maximum_overflow_mm"] == pytest.approx(180)


def test_level_name_and_index_resolve_consistently() -> None:
    candidate = base_candidate()
    candidate["building"]["openings"] = [
        opening(level="Level 1"),
        opening(level=0, offset=3_000),
    ]
    level_metric = calculate_prototype_metrics(candidate)["metrics"][
        "opening_level_reference"
    ]
    assert level_metric["status"] == "COMPLETE"
    assert level_metric["resolved_count"] == 2


def test_missing_or_mismatched_level_is_not_inferred() -> None:
    candidate = base_candidate()
    missing = opening()
    missing.pop("level")
    candidate["building"]["openings"] = [missing, opening(level="Missing Level")]
    result = calculate_prototype_metrics(candidate)
    level_metric = result["metrics"]["opening_level_reference"]
    assert level_metric["status"] == "PARTIAL"
    assert level_metric["unknown_count"] == 2


def test_missing_wall_assignment_is_partial_not_inferred() -> None:
    candidate = base_candidate()
    item = opening()
    item.pop("wall")
    candidate["building"]["openings"] = [item]
    result = calculate_prototype_metrics(candidate)
    assert result["metrics"]["opening_distribution"]["status"] == "PARTIAL"
    assert result["metrics"]["opening_bounds"]["unknown_count"] == 1


def test_wall_level_consistency_is_not_calculated_without_independent_wall_data() -> None:
    metric = result_for(opening())["metrics"]["wall_opening_level_consistency"]
    assert metric["status"] == "NOT_CALCULATED"
    assert metric["consistency_ratio"] is None
    assert "must not be inferred" in metric["warnings"][0]


def test_compactness_is_scale_invariant_and_not_a_quality_claim() -> None:
    square = result_for(width=8_000, depth=8_000)["metrics"][
        "footprint_geometry"
    ]
    scaled = result_for(width=16_000, depth=16_000)["metrics"][
        "footprint_geometry"
    ]
    elongated = result_for(width=16_000, depth=4_000)["metrics"][
        "footprint_geometry"
    ]
    assert square["compactness_4pi_a_over_p2"] == pytest.approx(
        scaled["compactness_4pi_a_over_p2"]
    )
    assert square["compactness_4pi_a_over_p2"] > elongated[
        "compactness_4pi_a_over_p2"
    ]


def test_irregular_footprint_is_not_inferred_from_unversioned_vertices() -> None:
    candidate = base_candidate()
    candidate["building"]["footprint"] = {
        "vertices": [[0, 0], [8_000, 0], [5_000, 4_000], [0, 6_000]]
    }
    metric = calculate_prototype_metrics(candidate)["metrics"]["footprint_geometry"]
    assert metric["status"] == "NOT_CALCULATED"
    assert metric["bounding_box_fill_ratio"] is None


@pytest.mark.parametrize(
    "width,depth",
    [(0, 8_000), (8_000, 0), (None, 8_000), (True, 8_000), (math.nan, 8_000)],
)
def test_degenerate_or_nonfinite_footprint_is_not_calculated(
    width: object, depth: object
) -> None:
    candidate = base_candidate()
    candidate["building"]["footprint"] = {"width": width, "depth": depth}
    metric = calculate_prototype_metrics(candidate)["metrics"]["footprint_geometry"]
    assert metric["status"] == "NOT_CALCULATED"
    assert metric["area_mm2"] is None


def test_malformed_input_does_not_raise() -> None:
    assert calculate_prototype_metrics(None)["status"] == "NOT_CALCULATED"
    assert calculate_prototype_metrics({"building": None})[
        "status"
    ] == "NOT_CALCULATED"


def test_warning_order_is_deterministic() -> None:
    candidate = base_candidate()
    candidate["building"]["openings"] = [None, {"type": "window"}]
    first = calculate_prototype_metrics(candidate)
    second = calculate_prototype_metrics(candidate)
    assert first["warnings"] == sorted(first["warnings"])
    assert first["warnings"] == second["warnings"]


def test_fixture_metrics_create_expected_observable_differences() -> None:
    normal = result_for(opening(offset=1_000), opening(wall="north", offset=4_000))
    abnormal = result_for(
        opening(offset=1_000),
        opening(offset=1_000),
        opening(offset=9_500, width=1_200),
    )
    assert normal["metrics"]["opening_collisions"][
        "intersecting_pair_count"
    ] < abnormal["metrics"]["opening_collisions"]["intersecting_pair_count"]
    assert normal["metrics"]["opening_bounds"][
        "out_of_bounds_count"
    ] < abnormal["metrics"]["opening_bounds"]["out_of_bounds_count"]


def test_report_statistics_include_session_unique_value_counts(tmp_path: Path) -> None:
    first = base_candidate()
    second = base_candidate()
    first["building"]["openings"] = [opening()]
    second["building"]["openings"] = [opening(), opening(offset=3_000)]
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    first_path.write_text(json.dumps(first), encoding="utf-8")
    second_path.write_text(json.dumps(second), encoding="utf-8")
    report, exit_code = build_report([first_path, second_path])
    statistic = report["summary"]["metric_statistics"][
        "opening_distribution.opening_count"
    ]
    assert exit_code == 0
    assert statistic["calculated_count"] == 2
    assert statistic["unique_value_count"] == 2
    assert statistic["minimum"] == 1
    assert statistic["maximum"] == 2
    assert statistic["session_unique_value_count"] == {
        "first": 1,
        "second": 1,
    }


def test_candidate_session_reads_current_json_path_field(tmp_path: Path) -> None:
    candidate_path = tmp_path / "candidate.json"
    candidate_path.write_text(json.dumps(base_candidate()), encoding="utf-8")
    session_path = tmp_path / "session.json"
    session_path.write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_index": 1,
                        "json_path": str(candidate_path),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    report, exit_code = build_report([session_path])
    assert exit_code == 0
    assert report["summary"]["record_count"] == 1


def test_report_errors_do_not_store_local_absolute_paths(tmp_path: Path) -> None:
    missing = tmp_path / "private" / "missing.json"
    report, exit_code = build_report([missing])
    assert exit_code == 1
    assert str(tmp_path) not in json.dumps(report)
    assert report["errors"] == [
        "missing.json could not be read as JSON (FileNotFoundError)."
    ]


def test_summary_rejects_bool_nan_and_infinity_as_numbers() -> None:
    records = [
        {
            "session_id": "fixture",
            "candidate_id": 1,
            "result": {
                "metrics": {
                    "values": {
                        "bool": True,
                        "nan": math.nan,
                        "infinity": math.inf,
                        "number": 2,
                    }
                }
            },
        }
    ]
    summary = summarize_results(records)["metric_statistics"]
    assert list(summary) == ["values.number"]


def test_prototype_has_no_network_or_dangerous_execution() -> None:
    source = (ROOT / "tools" / "simulate_candidate_quality_metrics.py").read_text(
        encoding="utf-8"
    ).lower()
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
    ):
        assert token not in source


def test_prototype_does_not_import_production_score_or_selection() -> None:
    source = (ROOT / "tools" / "simulate_candidate_quality_metrics.py").read_text(
        encoding="utf-8"
    )
    assert "candidate_quality_score" not in source
    assert "select_best_candidate" not in source
