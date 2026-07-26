from __future__ import annotations

import math
from itertools import combinations
from typing import Any

try:
    from tools.validate_archseed import DEFAULT_WINDOW_SILL_HEIGHT_MM
except ModuleNotFoundError:
    from validate_archseed import DEFAULT_WINDOW_SILL_HEIGHT_MM


OPENING_QUALITY_METRICS_SCHEMA_VERSION = "1.0"
LENGTH_TOLERANCE_MM = 0.000001
WALL_ORDER = ("north", "south", "east", "west")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _level_index(reference: Any, levels: list[Any]) -> int | None:
    if isinstance(reference, bool):
        return None
    if isinstance(reference, int):
        return reference if 0 <= reference < len(levels) else None
    if isinstance(reference, str) and reference:
        for index, level in enumerate(levels):
            if isinstance(level, dict) and level.get("name") == reference:
                return index
    return None


def _warning(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _wall_span(wall: str, width: float, depth: float) -> float:
    return width if wall in ("north", "south") else depth


def _normalized_entropy(values: list[float]) -> float | None:
    total = sum(values)
    if total <= 0:
        return None
    probabilities = [value / total for value in values if value > 0]
    entropy = -sum(value * math.log(value) for value in probabilities)
    return entropy / math.log(len(values))


def _gini(values: list[float]) -> float | None:
    total = sum(values)
    if total <= 0:
        return None
    pair_difference = sum(abs(left - right) for left in values for right in values)
    return pair_difference / (2.0 * len(values) * total)


def _empty_distribution(status: str) -> dict[str, Any]:
    return {
        "calculation_status": status,
        "opening_count": None,
        "analyzed_opening_count": 0,
        "opening_count_by_wall": {wall: None for wall in WALL_ORDER},
        "opening_nominal_width_by_wall": {wall: None for wall in WALL_ORDER},
        "maximum_wall_concentration_ratio": None,
        "normalized_shannon_entropy": None,
        "gini_coefficient": None,
        "wall_count_density": {wall: None for wall in WALL_ORDER},
        "nominal_width_coverage_by_wall": {
            wall: None for wall in WALL_ORDER
        },
    }


def _empty_collision(status: str) -> dict[str, Any]:
    return {
        "calculation_status": status,
        "analyzed_opening_count": 0,
        "exact_duplicate_pair_count": None,
        "overlapping_pair_count": None,
        "total_overlap_area": None,
        "maximum_overlap_ratio": None,
    }


def _parse_openings(
    openings: Any,
    levels: list[Any],
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, str]], int | None]:
    if not isinstance(openings, list):
        return (
            [],
            ["$.building.openings"],
            [
                _warning(
                    "OPENINGS_NOT_ARRAY",
                    "$.building.openings is not an array.",
                )
            ],
            None,
        )

    parsed: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    warnings: list[dict[str, str]] = []
    for index, opening in enumerate(openings):
        path = f"$.building.openings[{index}]"
        if not isinstance(opening, dict):
            missing_fields.append(path)
            warnings.append(
                _warning("OPENING_NOT_OBJECT", f"{path} is not an object.")
            )
            continue

        opening_type = opening.get("type")
        wall = opening.get("wall")
        level = _level_index(opening.get("level"), levels)
        offset = _number(opening.get("offset_mm"))
        width = _number(opening.get("width_mm"))
        height = _number(opening.get("height_mm"))
        default_sill = (
            DEFAULT_WINDOW_SILL_HEIGHT_MM if opening_type == "window" else 0
        )
        sill = _number(opening.get("sill_height_mm", default_sill))

        invalid: list[str] = []
        if opening_type not in ("window", "door"):
            invalid.append("type")
        if wall not in WALL_ORDER:
            invalid.append("wall")
        if level is None:
            invalid.append("level")
        if offset is None:
            invalid.append("offset_mm")
        if width is None or width <= 0:
            invalid.append("width_mm")
        if height is None or height <= 0:
            invalid.append("height_mm")
        if sill is None or sill < 0:
            invalid.append("sill_height_mm")
        if invalid:
            missing_fields.extend(f"{path}.{name}" for name in invalid)
            warnings.append(
                _warning(
                    "OPENING_FIELDS_UNAVAILABLE",
                    f"{path} could not be analyzed: {', '.join(sorted(invalid))}.",
                )
            )
            continue

        parsed.append(
            {
                "source_index": index,
                "type": opening_type,
                "wall": wall,
                "level_index": level,
                "offset_mm": offset,
                "width_mm": width,
                "height_mm": height,
                "sill_height_mm": sill,
            }
        )
    return parsed, missing_fields, warnings, len(openings)


def _distribution_metrics(
    parsed: list[dict[str, Any]],
    opening_count: int | None,
    width: float | None,
    depth: float | None,
    level_count: int,
) -> tuple[dict[str, Any], list[str], list[dict[str, str]]]:
    missing_fields: list[str] = []
    warnings: list[dict[str, str]] = []
    if (
        opening_count is None
        or width is None
        or depth is None
        or width <= 0
        or depth <= 0
        or level_count <= 0
    ):
        if width is None or width <= 0:
            missing_fields.append("$.building.footprint.width")
        if depth is None or depth <= 0:
            missing_fields.append("$.building.footprint.depth")
        if level_count <= 0:
            missing_fields.append("$.building.levels")
        warnings.append(
            _warning(
                "DISTRIBUTION_INPUT_UNAVAILABLE",
                "Positive footprint dimensions, levels, and an openings array "
                "are required for distribution metrics.",
            )
        )
        return _empty_distribution("NOT_CALCULATED"), missing_fields, warnings

    counts = {wall: 0 for wall in WALL_ORDER}
    nominal_widths = {wall: 0.0 for wall in WALL_ORDER}
    for opening in parsed:
        counts[opening["wall"]] += 1
        nominal_widths[opening["wall"]] += opening["width_mm"]

    available_lengths = {
        wall: _wall_span(wall, width, depth) * level_count
        for wall in WALL_ORDER
    }
    analyzed_count = len(parsed)
    status = "COMPLETE" if analyzed_count == opening_count else "PARTIAL"
    count_values = [float(counts[wall]) for wall in WALL_ORDER]
    return (
        {
            "calculation_status": status,
            "opening_count": opening_count,
            "analyzed_opening_count": analyzed_count,
            "opening_count_by_wall": counts,
            "opening_nominal_width_by_wall": nominal_widths,
            "maximum_wall_concentration_ratio": (
                max(count_values) / analyzed_count if analyzed_count else None
            ),
            "normalized_shannon_entropy": _normalized_entropy(count_values),
            "gini_coefficient": _gini(count_values),
            "wall_count_density": {
                wall: counts[wall] / available_lengths[wall]
                for wall in WALL_ORDER
            },
            "nominal_width_coverage_by_wall": {
                wall: nominal_widths[wall] / available_lengths[wall]
                for wall in WALL_ORDER
            },
        },
        missing_fields,
        warnings,
    )


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= LENGTH_TOLERANCE_MM


def _same_opening(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        left["level_index"] == right["level_index"]
        and left["wall"] == right["wall"]
        and left["type"] == right["type"]
        and all(
            _close(left[key], right[key])
            for key in ("offset_mm", "width_mm", "height_mm", "sill_height_mm")
        )
    )


def _intersection_area(left: dict[str, Any], right: dict[str, Any]) -> float:
    if (
        left["level_index"] != right["level_index"]
        or left["wall"] != right["wall"]
    ):
        return 0.0
    horizontal = (
        min(
            left["offset_mm"] + left["width_mm"],
            right["offset_mm"] + right["width_mm"],
        )
        - max(left["offset_mm"], right["offset_mm"])
    )
    vertical = (
        min(
            left["sill_height_mm"] + left["height_mm"],
            right["sill_height_mm"] + right["height_mm"],
        )
        - max(left["sill_height_mm"], right["sill_height_mm"])
    )
    if horizontal <= LENGTH_TOLERANCE_MM or vertical <= LENGTH_TOLERANCE_MM:
        return 0.0
    return horizontal * vertical


def _collision_metrics(
    parsed: list[dict[str, Any]],
    opening_count: int | None,
) -> dict[str, Any]:
    if opening_count is None:
        return _empty_collision("NOT_CALCULATED")

    duplicate_pairs = 0
    overlapping_pairs = 0
    total_overlap_area = 0.0
    maximum_overlap_ratio = 0.0
    for left, right in combinations(parsed, 2):
        if _same_opening(left, right):
            duplicate_pairs += 1
            continue
        overlap_area = _intersection_area(left, right)
        if overlap_area <= 0:
            continue
        overlapping_pairs += 1
        total_overlap_area += overlap_area
        smaller_area = min(
            left["width_mm"] * left["height_mm"],
            right["width_mm"] * right["height_mm"],
        )
        maximum_overlap_ratio = max(
            maximum_overlap_ratio, overlap_area / smaller_area
        )

    return {
        "calculation_status": (
            "COMPLETE" if len(parsed) == opening_count else "PARTIAL"
        ),
        "analyzed_opening_count": len(parsed),
        "exact_duplicate_pair_count": duplicate_pairs,
        "overlapping_pair_count": overlapping_pairs,
        "total_overlap_area": total_overlap_area,
        "maximum_overlap_ratio": maximum_overlap_ratio,
    }


def calculate_opening_quality_metrics(
    archseed_json: dict[str, Any] | None,
    *,
    validation_status: str,
) -> dict[str, Any]:
    base = {
        "opening_quality_metrics_schema_version": (
            OPENING_QUALITY_METRICS_SCHEMA_VERSION
        ),
        "calculation_status": "NOT_CALCULATED",
        "distribution": _empty_distribution("NOT_CALCULATED"),
        "collision": _empty_collision("NOT_CALCULATED"),
        "missing_fields": [],
        "warnings": [],
        "tolerance": LENGTH_TOLERANCE_MM,
        "tolerance_unit": "mm",
    }
    if validation_status != "VALID":
        base["warnings"] = [
            _warning(
                "CANDIDATE_NOT_VALID",
                "Opening quality metrics require a VALID candidate.",
            )
        ]
        return base
    if not isinstance(archseed_json, dict):
        base["missing_fields"] = ["$"]
        base["warnings"] = [
            _warning("CANDIDATE_UNAVAILABLE", "Candidate JSON is unavailable.")
        ]
        return base
    building = archseed_json.get("building")
    if not isinstance(building, dict):
        base["missing_fields"] = ["$.building"]
        base["warnings"] = [
            _warning(
                "BUILDING_UNAVAILABLE",
                "$.building is unavailable.",
            )
        ]
        return base

    levels_value = building.get("levels")
    levels = levels_value if isinstance(levels_value, list) else []
    footprint = building.get("footprint")
    width = depth = None
    if isinstance(footprint, dict):
        width = _number(footprint.get("width"))
        depth = _number(footprint.get("depth"))

    parsed, missing, warnings, opening_count = _parse_openings(
        building.get("openings", []),
        levels,
    )
    distribution, distribution_missing, distribution_warnings = (
        _distribution_metrics(
            parsed,
            opening_count,
            width,
            depth,
            len(levels),
        )
    )
    collision = _collision_metrics(parsed, opening_count)
    warnings.extend(distribution_warnings)
    missing.extend(distribution_missing)
    if collision["exact_duplicate_pair_count"]:
        warnings.append(
            _warning(
                "EXACT_DUPLICATE_OPENINGS_DETECTED",
                "One or more exact duplicate opening pairs were detected.",
            )
        )
    if collision["overlapping_pair_count"]:
        warnings.append(
            _warning(
                "OVERLAPPING_OPENINGS_DETECTED",
                "One or more non-duplicate overlapping opening pairs were detected.",
            )
        )

    statuses = (
        distribution["calculation_status"],
        collision["calculation_status"],
    )
    if all(status == "COMPLETE" for status in statuses):
        calculation_status = "COMPLETE"
    elif all(status == "NOT_CALCULATED" for status in statuses):
        calculation_status = "NOT_CALCULATED"
    else:
        calculation_status = "PARTIAL"

    base.update(
        {
            "calculation_status": calculation_status,
            "distribution": distribution,
            "collision": collision,
            "missing_fields": sorted(set(missing)),
            "warnings": sorted(
                warnings,
                key=lambda item: (item["code"], item["message"]),
            ),
        }
    )
    return base
