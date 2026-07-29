from __future__ import annotations

import json
import math

import pytest

from tools.candidate_policy3_metrics import (
    calculate_policy3_foundation_metrics,
)


def candidate(
    *,
    width: object = 6000,
    depth: object = 6000,
    openings: object | None = None,
) -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "units": "mm",
        "building": {
            "footprint": {"width": width, "depth": depth},
            "levels": [{"name": "Level 1", "height": 3000}],
            "openings": (
                [
                    {
                        "type": "window",
                        "level": "Level 1",
                        "wall": "north",
                        "offset_mm": 500,
                        "width_mm": 1200,
                        "height_mm": 1000,
                        "sill_height_mm": 900,
                    }
                ]
                if openings is None
                else openings
            ),
        },
    }


def calculate(value: dict | None, status: str = "VALID") -> dict:
    return calculate_policy3_foundation_metrics(
        value,
        validation_status=status,
    )


def test_square_footprint_metrics_are_deterministic() -> None:
    result = calculate(candidate())
    footprint = result["footprint"]

    assert result["candidate_quality_metrics_schema_version"] == "2.0"
    assert result["geometry_quality_metrics_schema_version"] == "1.0"
    assert result["footprint_quality_metrics_schema_version"] == "1.0"
    assert result["calculation_status"] == "COMPLETE"
    assert footprint["footprint_perimeter_mm"] == 24000
    assert footprint["perimeter_to_area_ratio_per_mm"] == pytest.approx(
        24000 / 36000000
    )
    assert footprint["normalized_compactness"] == pytest.approx(math.pi / 4)
    assert footprint["footprint_aspect_deviation"] == 0
    assert result == calculate(json.loads(json.dumps(candidate())))


def test_elongated_footprint_uses_log_aspect_deviation() -> None:
    result = calculate(candidate(width=12000, depth=3000))
    footprint = result["footprint"]

    assert footprint["footprint_aspect_deviation"] == pytest.approx(math.log(4))
    assert footprint["normalized_compactness"] < math.pi / 4


@pytest.mark.parametrize(
    ("width", "depth"),
    [
        (0, 6000),
        (-1, 6000),
        (None, 6000),
        (True, 6000),
        (float("nan"), 6000),
        (float("inf"), 6000),
        (6000, 0),
    ],
)
def test_invalid_footprint_is_not_calculated(
    width: object,
    depth: object,
) -> None:
    result = calculate(candidate(width=width, depth=depth))

    assert result["calculation_status"] == "PARTIAL"
    assert result["footprint"]["calculation_status"] == "NOT_CALCULATED"
    assert result["footprint"]["normalized_compactness"] is None
    expected_warning = (
        "FOOTPRINT_GEOMETRY_DEGENERATE"
        if (
            isinstance(width, (int, float))
            and not isinstance(width, bool)
            and math.isfinite(width)
            and width <= 0
        )
        or (
            isinstance(depth, (int, float))
            and not isinstance(depth, bool)
            and math.isfinite(depth)
            and depth <= 0
        )
        else "FOOTPRINT_GEOMETRY_UNAVAILABLE"
    )
    assert result["warnings"][0]["code"] == expected_warning
    json.dumps(result, allow_nan=False)


def test_empty_openings_are_complete_with_explicit_identity_ratios() -> None:
    result = calculate(candidate(openings=[]))
    openings = result["opening_assignment"]

    assert openings["calculation_status"] == "COMPLETE"
    assert openings["opening_count"] == 0
    assert openings["opening_geometry_completeness_ratio"] == 1
    assert openings["wall_assignment_coverage_ratio"] == 1
    assert openings["level_reference_coverage_ratio"] == 1


def test_mixed_openings_report_completeness_and_assignment_independently() -> None:
    value = candidate(
        openings=[
            {
                "type": "door",
                "level": 0,
                "wall": "east",
                "offset_mm": 100,
                "width_mm": 900,
                "height_mm": 2100,
            },
            {
                "type": "window",
                "level": "missing",
                "wall": "diagonal",
                "offset_mm": 200,
                "width_mm": None,
                "height_mm": 1000,
            },
        ]
    )
    result = calculate(value)
    openings = result["opening_assignment"]

    assert result["calculation_status"] == "PARTIAL"
    assert openings["opening_geometry_complete_count"] == 1
    assert openings["opening_geometry_incomplete_count"] == 1
    assert openings["opening_geometry_completeness_ratio"] == 0.5
    assert openings["supported_wall_reference_count"] == 1
    assert openings["unsupported_wall_reference_count"] == 1
    assert openings["wall_assignment_coverage_ratio"] == 0.5
    assert openings["level_reference_resolved_count"] == 1
    assert openings["level_reference_unresolved_count"] == 1
    assert openings["level_reference_coverage_ratio"] == 0.5
    assert [warning["code"] for warning in result["warnings"]] == [
        "OPENING_GEOMETRY_INCOMPLETE",
        "UNSUPPORTED_WALL_REFERENCE",
        "UNRESOLVED_LEVEL_REFERENCE",
    ]
    assert result["missing_fields"] == sorted(result["missing_fields"])


def test_invalid_candidate_is_not_calculated() -> None:
    result = calculate(candidate(), status="INVALID")

    assert result["calculation_status"] == "NOT_CALCULATED"
    assert result["warnings"][0]["code"] == "CANDIDATE_NOT_VALID"


def test_opening_array_wrong_type_is_not_calculated() -> None:
    result = calculate(candidate(openings={"bad": "shape"}))

    assert result["calculation_status"] == "PARTIAL"
    assert result["opening_assignment"]["calculation_status"] == (
        "NOT_CALCULATED"
    )
    assert "$.building.openings" in result["missing_fields"]
