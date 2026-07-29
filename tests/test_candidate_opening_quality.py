from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from tools.analyze_candidate_scores import analyze_opening_quality
from tools.candidate_opening_quality import (
    LENGTH_TOLERANCE_MM,
    OPENING_QUALITY_METRICS_SCHEMA_VERSION,
    calculate_opening_quality_metrics,
)
from tools.generate_candidates_with_lmstudio import select_best_candidate
from tools.simulate_candidate_quality_metrics import calculate_prototype_metrics


ROOT = Path(__file__).resolve().parents[1]
REPRESENTATIVE_CASES = (
    ROOT / "tests" / "fixtures" / "opening_metrics_representative_cases.json"
)
EXAMPLES = (
    "simple_house.v0.1.json",
    "small_office.v0.1.json",
    "two_story_box.v0.1.json",
    "compact_house.v0.1.json",
    "house_with_openings.v0.1.json",
)


def opening(
    *,
    opening_type: str = "window",
    level: str | int = "Level 1",
    wall: str = "north",
    offset: float = 100,
    width: float = 1000,
    height: float = 1000,
    sill: float | None = 900,
) -> dict:
    value = {
        "type": opening_type,
        "level": level,
        "wall": wall,
        "offset_mm": offset,
        "width_mm": width,
        "height_mm": height,
    }
    if sill is not None:
        value["sill_height_mm"] = sill
    return value


def candidate(openings: list | object, *, footprint: object | None = None) -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "project": {"name": "Opening Metrics"},
        "units": "mm",
        "building": {
            "footprint": (
                {"width": 10_000, "depth": 8_000}
                if footprint is None
                else footprint
            ),
            "levels": [
                {"name": "Level 1", "height": 3000},
                {"name": "Level 2", "height": 3000},
            ],
            "roof": {"type": "flat", "parapetHeight": 300},
            "openings": openings,
        },
    }


def calculate(value: dict) -> dict:
    return calculate_opening_quality_metrics(
        value,
        validation_status="VALID",
    )


def representative_candidate(openings: list) -> dict:
    return candidate(openings)


def collision_fixture() -> dict:
    return candidate(
        [
            opening(),
            opening(),
            opening(
                opening_type="door",
                offset=600,
                width=1000,
                height=2100,
                sill=0,
            ),
            opening(
                level="Level 2",
                wall="east",
                offset=2000,
                width=500,
                height=800,
                sill=1000,
            ),
        ]
    )


@pytest.mark.parametrize("filename", EXAMPLES)
def test_existing_samples_produce_complete_opening_metrics(filename: str) -> None:
    value = json.loads(
        (ROOT / "examples" / filename).read_text(encoding="utf-8")
    )
    result = calculate(value)
    assert result["calculation_status"] == "COMPLETE"
    assert result["distribution"]["calculation_status"] == "COMPLETE"
    assert result["collision"]["calculation_status"] == "COMPLETE"


def test_distribution_metrics_are_deterministic() -> None:
    result = calculate(collision_fixture())
    distribution = result["distribution"]

    assert result["calculation_status"] == "COMPLETE"
    assert distribution["opening_count_by_wall"] == {
        "north": 3,
        "south": 0,
        "east": 1,
        "west": 0,
    }
    assert distribution["opening_nominal_width_by_wall"] == {
        "north": 3000.0,
        "south": 0.0,
        "east": 500.0,
        "west": 0.0,
    }
    assert distribution["maximum_wall_concentration_ratio"] == pytest.approx(0.75)
    expected_entropy = -(0.75 * math.log(0.75) + 0.25 * math.log(0.25))
    assert distribution["normalized_shannon_entropy"] == pytest.approx(
        expected_entropy / math.log(4)
    )
    assert distribution["gini_coefficient"] == pytest.approx(0.625)
    assert distribution["wall_count_density"]["north"] == pytest.approx(
        3 / 20_000
    )
    assert distribution["nominal_width_coverage_by_wall"][
        "east"
    ] == pytest.approx(500 / 16_000)


def test_collision_metrics_exclude_exact_duplicates_from_overlaps() -> None:
    collision = calculate(collision_fixture())["collision"]

    assert collision["exact_duplicate_pair_count"] == 1
    assert collision["overlapping_pair_count"] == 2
    assert collision["total_overlap_area"] == pytest.approx(1_000_000)
    assert collision["maximum_overlap_ratio"] == pytest.approx(0.5)


def test_touching_openings_are_not_overlapping() -> None:
    result = calculate(
        candidate(
            [
                opening(offset=0, width=1000),
                opening(offset=1000, width=1000),
            ]
        )
    )
    assert result["collision"]["overlapping_pair_count"] == 0
    assert result["collision"]["total_overlap_area"] == 0


def test_openings_on_different_walls_or_levels_do_not_collide() -> None:
    result = calculate(
        candidate(
            [
                opening(wall="north", level="Level 1"),
                opening(wall="south", level="Level 1"),
                opening(wall="north", level="Level 2"),
            ]
        )
    )
    assert result["collision"]["exact_duplicate_pair_count"] == 0
    assert result["collision"]["overlapping_pair_count"] == 0


def test_empty_openings_are_complete_without_invented_distribution_ratios() -> None:
    result = calculate(candidate([]))

    assert result["calculation_status"] == "COMPLETE"
    assert result["distribution"]["opening_count"] == 0
    assert result["distribution"]["maximum_wall_concentration_ratio"] is None
    assert result["distribution"]["normalized_shannon_entropy"] is None
    assert result["distribution"]["gini_coefficient"] is None
    assert result["collision"]["exact_duplicate_pair_count"] == 0
    assert result["warnings"] == []


def test_collision_remains_calculable_when_distribution_input_is_missing() -> None:
    result = calculate(candidate([opening(), opening()], footprint={}))

    assert result["calculation_status"] == "PARTIAL"
    assert result["distribution"]["calculation_status"] == "NOT_CALCULATED"
    assert result["collision"]["calculation_status"] == "COMPLETE"
    assert result["collision"]["exact_duplicate_pair_count"] == 1
    assert "$.building.footprint.width" in result["missing_fields"]


def test_malformed_opening_is_partial_and_does_not_stop_other_metrics() -> None:
    result = calculate(candidate([opening(), {"type": "window"}]))

    assert result["calculation_status"] == "PARTIAL"
    assert result["distribution"]["analyzed_opening_count"] == 1
    assert result["collision"]["analyzed_opening_count"] == 1
    assert result["warnings"][0]["code"] == "OPENING_FIELDS_UNAVAILABLE"


def test_invalid_candidate_is_not_calculated() -> None:
    result = calculate_opening_quality_metrics(
        collision_fixture(),
        validation_status="INVALID",
    )
    assert result["calculation_status"] == "NOT_CALCULATED"
    assert result["distribution"]["calculation_status"] == "NOT_CALCULATED"
    assert result["collision"]["calculation_status"] == "NOT_CALCULATED"


def test_tolerance_is_explicit_and_fixed_in_millimeters() -> None:
    result = calculate(candidate([]))
    assert LENGTH_TOLERANCE_MM == 0.000001
    assert result["tolerance"] == LENGTH_TOLERANCE_MM
    assert result["tolerance_unit"] == "mm"
    assert (
        result["opening_quality_metrics_schema_version"]
        == OPENING_QUALITY_METRICS_SCHEMA_VERSION
    )


def test_values_within_tolerance_are_exact_duplicates() -> None:
    result = calculate(
        candidate(
            [
                opening(offset=100),
                opening(offset=100 + LENGTH_TOLERANCE_MM / 2),
            ]
        )
    )
    assert result["collision"]["exact_duplicate_pair_count"] == 1
    assert result["collision"]["overlapping_pair_count"] == 0


def test_values_at_tolerance_are_duplicates_but_beyond_are_not() -> None:
    at_boundary = calculate(
        candidate([opening(offset=100), opening(offset=100 + LENGTH_TOLERANCE_MM)])
    )
    outside = calculate(
        candidate(
            [
                opening(offset=100),
                opening(offset=100 + LENGTH_TOLERANCE_MM * 1.01),
            ]
        )
    )
    assert at_boundary["collision"]["exact_duplicate_pair_count"] == 1
    assert outside["collision"]["exact_duplicate_pair_count"] == 0
    assert outside["collision"]["overlapping_pair_count"] == 1


@pytest.mark.parametrize(
    "field",
    ["offset_mm", "width_mm", "height_mm", "sill_height_mm"],
)
def test_each_numeric_identity_field_outside_tolerance_breaks_duplicate(
    field: str,
) -> None:
    changed = opening()
    changed[field] += LENGTH_TOLERANCE_MM * 1.01
    result = calculate(candidate([opening(), changed]))
    assert result["collision"]["exact_duplicate_pair_count"] == 0


def test_three_duplicates_create_three_unordered_pairs() -> None:
    result = calculate(candidate([opening(), opening(), opening()]))
    assert result["collision"]["exact_duplicate_pair_count"] == 3
    assert result["collision"]["overlapping_pair_count"] == 0
    assert result["warnings"] == [
        {
            "code": "EXACT_DUPLICATE_OPENINGS_DETECTED",
            "message": "One or more exact duplicate opening pairs were detected.",
        }
    ]


def test_same_geometry_with_different_type_is_nonduplicate_overlap() -> None:
    result = calculate(
        candidate([opening(), opening(opening_type="door", sill=900)])
    )
    assert result["collision"]["exact_duplicate_pair_count"] == 0
    assert result["collision"]["overlapping_pair_count"] == 1
    assert result["collision"]["maximum_overlap_ratio"] == 1


def test_complete_containment_uses_smaller_opening_for_overlap_ratio() -> None:
    result = calculate(
        candidate(
            [
                opening(offset=0, width=2000, height=2000, sill=0),
                opening(offset=500, width=500, height=500, sill=500),
            ]
        )
    )
    assert result["collision"]["overlapping_pair_count"] == 1
    assert result["collision"]["total_overlap_area"] == 250_000
    assert result["collision"]["maximum_overlap_ratio"] == 1


def test_horizontal_or_vertical_only_intersection_is_not_overlap() -> None:
    horizontal_only = calculate(
        candidate(
            [
                opening(offset=0, sill=0),
                opening(offset=500, sill=1000),
            ]
        )
    )
    vertical_only = calculate(
        candidate(
            [
                opening(offset=0, sill=0),
                opening(offset=1000, sill=500),
            ]
        )
    )
    assert horizontal_only["collision"]["overlapping_pair_count"] == 0
    assert vertical_only["collision"]["overlapping_pair_count"] == 0


def test_json_round_trip_and_repeated_calculation_are_identical() -> None:
    value = collision_fixture()
    round_tripped = json.loads(json.dumps(value, allow_nan=False))
    first = calculate(round_tripped)
    second = calculate(round_tripped)
    assert first == second
    assert list(first["distribution"]["opening_count_by_wall"]) == [
        "north",
        "south",
        "east",
        "west",
    ]
    assert first["warnings"] == sorted(
        first["warnings"],
        key=lambda item: (item["code"], item["message"]),
    )


def test_large_footprint_and_small_opening_remain_finite() -> None:
    value = candidate(
        [opening(width=0.01, height=0.01, sill=None)],
        footprint={"width": 1_000_000_000, "depth": 500_000_000},
    )
    first = calculate(value)
    second = calculate(json.loads(json.dumps(value)))
    assert first == second
    assert first["calculation_status"] == "COMPLETE"
    assert math.isfinite(
        first["distribution"]["nominal_width_coverage_by_wall"]["north"]
    )


def test_optional_sill_uses_existing_type_default_deterministically() -> None:
    result = calculate(candidate([opening(sill=None), opening(sill=None)]))
    assert result["calculation_status"] == "COMPLETE"
    assert result["collision"]["exact_duplicate_pair_count"] == 1
    assert not result["missing_fields"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("offset_mm", None),
        ("offset_mm", True),
        ("offset_mm", float("nan")),
        ("offset_mm", float("inf")),
        ("width_mm", None),
        ("height_mm", None),
        ("wall", "ceiling"),
    ],
)
def test_unusable_opening_values_are_partial_without_inference(
    field: str,
    value: object,
) -> None:
    malformed = opening()
    malformed[field] = value
    result = calculate(candidate([malformed]))
    assert result["calculation_status"] == "PARTIAL"
    assert result["distribution"]["analyzed_opening_count"] == 0
    assert result["collision"]["analyzed_opening_count"] == 0
    assert result["missing_fields"]
    json.dumps(result, allow_nan=False)


def test_prototype_and_production_match_for_shared_collision_fixture() -> None:
    value = collision_fixture()
    production = calculate(value)
    prototype = calculate_prototype_metrics(value)["metrics"]

    assert production["distribution"][
        "maximum_wall_concentration_ratio"
    ] == pytest.approx(
        prototype["opening_distribution"]["maximum_wall_concentration_ratio"]
    )
    assert production["distribution"]["normalized_shannon_entropy"] == pytest.approx(
        prototype["opening_distribution"]["normalized_shannon_entropy"]
    )
    assert production["collision"]["exact_duplicate_pair_count"] == (
        prototype["opening_collisions"]["exact_duplicate_pair_count"]
    )
    assert production["collision"]["overlapping_pair_count"] == (
        prototype["opening_collisions"]["overlap_pair_count_excluding_duplicates"]
    )
    assert production["collision"]["total_overlap_area"] == pytest.approx(
        prototype["opening_collisions"]["total_overlap_area_mm2"]
    )
    assert production["collision"]["maximum_overlap_ratio"] == pytest.approx(
        prototype["opening_collisions"]["maximum_pair_overlap_ratio"]
    )


def test_opening_metrics_do_not_change_candidate_selection() -> None:
    candidates = [
        {
            "candidate_index": 1,
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "opening_quality_metrics": {"collision": {"overlapping_pair_count": 9}},
        },
        {
            "candidate_index": 2,
            "final_validation_status": "VALID",
            "repair_status": "NOT_NEEDED",
            "opening_quality_metrics": {"collision": {"overlapping_pair_count": 0}},
        },
    ]
    selected, _reason = select_best_candidate(candidates)
    assert selected is candidates[0]


def test_representative_collision_dataset_matches_production_and_analysis() -> None:
    fixture = json.loads(REPRESENTATIVE_CASES.read_text(encoding="utf-8"))
    results = []
    expected_duplicate_total = 0
    expected_overlap_total = 0
    expected_overlap_area = 0.0

    for case in fixture["cases"]:
        expected = case["expected"]
        value = representative_candidate(case["openings"])
        first = calculate(value)
        second = calculate(json.loads(json.dumps(value, allow_nan=False)))
        collision = first["collision"]

        assert first == second, case["id"]
        assert first["calculation_status"] == expected["status"], case["id"]
        assert collision["exact_duplicate_pair_count"] == expected[
            "duplicates"
        ], case["id"]
        assert collision["overlapping_pair_count"] == expected[
            "overlaps"
        ], case["id"]
        assert collision["total_overlap_area"] == pytest.approx(
            expected["overlap_area"]
        ), case["id"]
        assert collision["maximum_overlap_ratio"] == pytest.approx(
            expected["maximum_overlap_ratio"]
        ), case["id"]
        assert [warning["code"] for warning in first["warnings"]] == expected[
            "warning_codes"
        ], case["id"]
        assert len(first["missing_fields"]) == expected[
            "missing_field_count"
        ], case["id"]
        assert first["missing_fields"] == sorted(first["missing_fields"])
        results.append({"opening_quality_metrics": first})
        expected_duplicate_total += expected["duplicates"]
        expected_overlap_total += expected["overlaps"]
        expected_overlap_area += expected["overlap_area"]

    analysis = analyze_opening_quality(results)
    assert analysis["collision_totals"]["exact_duplicate_pair_count"] == (
        expected_duplicate_total
    )
    assert analysis["collision_totals"]["overlapping_pair_count"] == (
        expected_overlap_total
    )
    assert analysis["collision_totals"]["total_overlap_area"] == pytest.approx(
        expected_overlap_area
    )
    assert analysis["collision_calculable_candidate_count"] == len(
        fixture["cases"]
    )


@pytest.mark.parametrize("openings", [None, "not-an-array", {"bad": "shape"}])
def test_non_array_openings_are_not_calculated_without_inference(
    openings: object,
) -> None:
    result = calculate(candidate(openings))
    assert result["calculation_status"] == "NOT_CALCULATED"
    assert result["distribution"]["calculation_status"] == "NOT_CALCULATED"
    assert result["collision"]["calculation_status"] == "NOT_CALCULATED"
    assert result["missing_fields"] == ["$.building.openings"]
    warning_codes = {warning["code"] for warning in result["warnings"]}
    assert warning_codes == {
        "DISTRIBUTION_INPUT_UNAVAILABLE",
        "OPENINGS_NOT_ARRAY",
    }


def test_all_invalid_openings_are_partial_and_json_serializable() -> None:
    result = calculate(
        candidate(
            [
                {"type": "window"},
                opening(wall="ceiling"),
                opening(width=True),
            ]
        )
    )
    assert result["calculation_status"] == "PARTIAL"
    assert result["distribution"]["calculation_status"] == "PARTIAL"
    assert result["collision"]["calculation_status"] == "PARTIAL"
    assert result["distribution"]["analyzed_opening_count"] == 0
    assert result["collision"]["analyzed_opening_count"] == 0
    json.dumps(result, allow_nan=False)
