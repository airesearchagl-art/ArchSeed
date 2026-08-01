from __future__ import annotations

import json
import math

import pytest

from tools.candidate_differentiation_metrics import (
    CANDIDATE_DIFFERENTIATION_METRICS_SCHEMA_VERSION,
    calculate_candidate_differentiation_metrics,
)
from tools.generate_candidates_with_lmstudio import select_best_candidate


def opening(
    *,
    opening_type: str = "window",
    level: str | int = "Level 1",
    wall: str = "north",
    offset: object = 1000,
    width: object = 1000,
    height: object = 1000,
    sill: object = 900,
) -> dict:
    return {
        "type": opening_type,
        "level": level,
        "wall": wall,
        "offset_mm": offset,
        "width_mm": width,
        "height_mm": height,
        "sill_height_mm": sill,
    }


def candidate(openings: object, *, width: object = 10_000, depth: object = 8_000) -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "units": "mm",
        "building": {
            "footprint": {"width": width, "depth": depth},
            "slabThickness": 180,
            "levels": [
                {"name": "Level 1", "height": 3000},
                {"name": "Level 2", "height": 3200},
            ],
            "openings": openings,
        },
    }


def calculate(value: dict | None, status: str = "VALID") -> dict:
    return calculate_candidate_differentiation_metrics(
        value,
        validation_status=status,
    )


def test_centered_opening_position_and_vertical_metrics() -> None:
    result = calculate(candidate([opening(offset=4500)]))
    position = result["components"]["position"]
    vertical = result["components"]["vertical_placement"]

    assert result["candidate_differentiation_metrics_schema_version"] == "1.0"
    assert result["calculation_status"] == "COMPLETE"
    assert position["normalized_center_position_mean"] == 0.5
    assert position["minimum_edge_clearance_ratio"] == pytest.approx(0.45)
    assert position["normalized_center_position_variance"] == 0
    assert vertical["sill_ratio_mean"] == pytest.approx(900 / 2820)
    assert vertical["vertical_center_ratio_mean"] == pytest.approx(1400 / 2820)


@pytest.mark.parametrize(
    ("offsets", "expected_gaps", "negative", "zero", "positive"),
    [
        ([0, 2000], [1000], 0, 0, 1),
        ([0, 1000], [0], 0, 1, 0),
        ([0, 500], [-500], 1, 0, 0),
    ],
)
def test_spacing_distinguishes_positive_touching_and_overlap(
    offsets: list[int],
    expected_gaps: list[int],
    negative: int,
    zero: int,
    positive: int,
) -> None:
    result = calculate(candidate([opening(offset=value) for value in offsets]))
    spacing = result["components"]["spacing"]
    assert spacing["wall_gap_distribution"][0]["gaps_mm"] == expected_gaps
    assert spacing["negative_gap_count"] == negative
    assert spacing["zero_gap_count"] == zero
    assert spacing["positive_gap_count"] == positive


def test_spacing_is_grouped_by_wall_and_level_and_order_independent() -> None:
    openings = [
        opening(offset=3000),
        opening(offset=0),
        opening(offset=1000, wall="east"),
        opening(offset=1000, level="Level 2"),
    ]
    first = calculate(candidate(openings))
    second = calculate(candidate(list(reversed(openings))))
    first_spacing = first["components"]["spacing"]
    second_spacing = second["components"]["spacing"]
    assert first_spacing["adjacent_gap_count"] == 1
    assert first_spacing["adjacent_gap_mean_mm"] == 2000
    assert first_spacing["normalized_gap_mean"] == 0.2
    assert first_spacing["adjacent_gap_mean_mm"] == second_spacing["adjacent_gap_mean_mm"]


def test_dimension_statistics_and_coefficients_are_deterministic() -> None:
    result = calculate(
        candidate(
            [
                opening(width=1000, height=1000),
                opening(offset=3000, width=2000, height=1000),
            ]
        )
    )
    dimensions = result["components"]["dimensions"]
    assert dimensions["width_mm"]["mean"] == 1500
    assert dimensions["width_mm"]["population_variance"] == 250_000
    assert dimensions["width_coefficient_of_variation"] == pytest.approx(1 / 3)
    assert dimensions["height_coefficient_of_variation"] == 0
    assert dimensions["area_coefficient_of_variation"] == pytest.approx(1 / 3)
    assert dimensions["unique_width_count"] == 2
    json.dumps(result, allow_nan=False)


def test_wall_coverage_uses_wall_span_and_all_levels() -> None:
    result = calculate(
        candidate(
            [
                opening(width=2000, wall="north"),
                opening(width=1000, wall="east"),
            ]
        )
    )
    coverage = result["components"]["wall_coverage"]
    assert coverage["nominal_width_coverage_by_wall"]["north"] == 0.1
    assert coverage["nominal_width_coverage_by_wall"]["east"] == 0.0625
    assert coverage["nonzero_coverage_wall_count"] == 2
    assert coverage["covered_wall_ratio"] == 0.5


def test_collision_normalization_reports_duplicate_overlap_and_affected() -> None:
    result = calculate(
        candidate(
            [
                opening(offset=0),
                opening(offset=0),
                opening(offset=500, width=1000),
            ]
        )
    )
    collision = result["components"]["collision_normalization"]
    assert collision["possible_unordered_pair_count"] == 3
    assert collision["exact_duplicate_pair_count"] == 1
    assert collision["overlapping_pair_count"] == 2
    assert collision["duplicate_pair_ratio"] == pytest.approx(1 / 3)
    assert collision["overlap_pair_ratio"] == pytest.approx(2 / 3)
    assert collision["affected_opening_ratio"] == 1
    assert collision["diagnostic_only"] is True


def test_zero_and_one_opening_avoid_division_by_zero() -> None:
    empty = calculate(candidate([]))
    single = calculate(candidate([opening()]))

    assert empty["calculation_status"] == "COMPLETE"
    assert empty["components"]["spacing"]["adjacent_gap_count"] == 0
    assert empty["components"]["collision_normalization"]["overlap_pair_ratio"] is None
    assert single["components"]["spacing"]["adjacent_gap_count"] == 0
    assert single["components"]["dimensions"]["width_mm"]["population_variance"] == 0


def test_out_of_bounds_values_are_not_clamped() -> None:
    result = calculate(candidate([opening(offset=-100, width=10_500)]))
    position = result["components"]["position"]
    row = position["opening_positions"][0]
    assert row["normalized_start_position"] == -0.01
    assert row["normalized_end_position"] == 1.04
    assert position["edge_overflow_opening_count"] == 1
    assert "OPENING_EDGE_OVERFLOW_OBSERVED" in {
        warning["code"] for warning in result["warnings"]
    }


@pytest.mark.parametrize("bad", [None, True, float("nan"), float("inf"), -1])
def test_invalid_dimension_is_partial_without_inference(bad: object) -> None:
    result = calculate(candidate([opening(width=bad)]))
    assert result["calculation_status"] == "PARTIAL"
    assert result["components"]["dimensions"]["calculation_status"] == "NOT_CALCULATED"
    assert result["missing_fields"]["dimensions"]


def test_unsupported_wall_and_unresolved_level_are_partial() -> None:
    result = calculate(candidate([opening(wall="diagonal", level="missing")]))
    assert result["calculation_status"] == "PARTIAL"
    assert result["components"]["position"]["calculation_status"] == "NOT_CALCULATED"
    assert result["components"]["spacing"]["calculation_status"] == "NOT_CALCULATED"
    assert result["components"]["vertical_placement"]["calculation_status"] == "NOT_CALCULATED"
    assert result["warnings"] == sorted(
        result["warnings"], key=lambda item: (item["code"], item["message"])
    )


@pytest.mark.parametrize(
    ("missing_key", "component"),
    [
        ("offset_mm", "position"),
        ("width_mm", "dimensions"),
        ("height_mm", "dimensions"),
    ],
)
def test_missing_opening_fields_are_recorded_by_component(
    missing_key: str,
    component: str,
) -> None:
    value = opening()
    value.pop(missing_key)
    result = calculate(candidate([value]))

    assert result["calculation_status"] == "PARTIAL"
    assert result["missing_fields"][component]
    assert result["components"][component]["calculation_status"] in {
        "PARTIAL",
        "NOT_CALCULATED",
    }


def test_missing_optional_sill_uses_the_validator_default() -> None:
    value = opening()
    value.pop("sill_height_mm")
    result = calculate(candidate([value]))

    assert result["calculation_status"] == "COMPLETE"
    assert result["components"]["vertical_placement"]["sill_ratio_mean"] == (
        pytest.approx(900 / 2820)
    )


def test_zero_wall_span_is_not_calculated_without_division_by_zero() -> None:
    result = calculate(candidate([opening()], width=0))

    assert result["calculation_status"] == "PARTIAL"
    assert result["components"]["position"]["calculation_status"] == (
        "NOT_CALCULATED"
    )
    assert result["components"]["wall_coverage"]["calculation_status"] in {
        "PARTIAL",
        "NOT_CALCULATED",
    }


def test_numeric_level_and_mixed_opening_types_remain_calculable() -> None:
    result = calculate(
        candidate(
            [
                opening(opening_type="window", level=0),
                opening(opening_type="door", level=1, offset=3000, sill=0),
            ]
        )
    )

    assert result["calculation_status"] == "COMPLETE"
    assert result["components"]["dimensions"]["analyzed_opening_count"] == 2
    assert result["components"]["vertical_placement"]["calculation_status"] == (
        "COMPLETE"
    )


def test_invalid_candidate_is_not_calculated() -> None:
    result = calculate(candidate([opening()]), status="INVALID")
    assert result["calculation_status"] == "NOT_CALCULATED"
    assert result["components"] == {}
    assert result["warnings"][0]["code"] == "CANDIDATE_NOT_VALID"


def test_repeated_calculation_and_json_round_trip_are_identical() -> None:
    value = candidate([opening(), opening(offset=3000, width=1500)])
    first = calculate(value)
    second = calculate(json.loads(json.dumps(value)))
    assert first == second
    assert first["candidate_differentiation_metrics_schema_version"] == (
        CANDIDATE_DIFFERENTIATION_METRICS_SCHEMA_VERSION
    )


def test_metrics_do_not_change_best_candidate_selection() -> None:
    candidates = [
        {
            "candidate_index": 1,
            "json_path": "one.json",
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "candidate_differentiation_metrics": {"arbitrary": 0},
        },
        {
            "candidate_index": 2,
            "json_path": "two.json",
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "candidate_differentiation_metrics": {"arbitrary": 100},
        },
    ]
    selected, _ = select_best_candidate(candidates)
    assert selected["candidate_index"] == 1
