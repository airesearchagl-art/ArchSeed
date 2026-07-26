from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from tools.candidate_opening_quality import (
    LENGTH_TOLERANCE_MM,
    OPENING_QUALITY_METRICS_SCHEMA_VERSION,
    calculate_opening_quality_metrics,
)
from tools.generate_candidates_with_lmstudio import select_best_candidate
from tools.simulate_candidate_quality_metrics import calculate_prototype_metrics


ROOT = Path(__file__).resolve().parents[1]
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
