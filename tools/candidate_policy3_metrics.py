from __future__ import annotations

import math
from typing import Any

try:
    from tools.validate_archseed import DEFAULT_WINDOW_SILL_HEIGHT_MM
except ModuleNotFoundError:
    from validate_archseed import DEFAULT_WINDOW_SILL_HEIGHT_MM


CANDIDATE_QUALITY_METRICS_SCHEMA_VERSION = "2.0"
GEOMETRY_QUALITY_METRICS_SCHEMA_VERSION = "1.0"
FOOTPRINT_QUALITY_METRICS_SCHEMA_VERSION = "1.0"
WALL_ORDER = ("north", "south", "east", "west")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _warning(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _level_resolves(reference: Any, levels: list[Any]) -> bool:
    if isinstance(reference, bool):
        return False
    if isinstance(reference, int):
        return 0 <= reference < len(levels)
    if isinstance(reference, str) and reference:
        return any(
            isinstance(level, dict) and level.get("name") == reference
            for level in levels
        )
    return False


def _empty_footprint(status: str) -> dict[str, Any]:
    return {
        "calculation_status": status,
        "footprint_perimeter_mm": None,
        "perimeter_to_area_ratio_per_mm": None,
        "normalized_compactness": None,
        "footprint_aspect_deviation": None,
        "aspect_deviation_formula": "abs(log(max(width, depth) / min(width, depth)))",
    }


def _empty_openings(status: str) -> dict[str, Any]:
    return {
        "calculation_status": status,
        "opening_count": None,
        "opening_geometry_complete_count": None,
        "opening_geometry_incomplete_count": None,
        "opening_geometry_completeness_ratio": None,
        "supported_wall_reference_count": None,
        "unsupported_wall_reference_count": None,
        "wall_assignment_coverage_ratio": None,
        "level_reference_resolved_count": None,
        "level_reference_unresolved_count": None,
        "level_reference_coverage_ratio": None,
        "opening_count_by_wall": {wall: None for wall in WALL_ORDER},
        "opening_nominal_width_by_wall_mm": {
            wall: None for wall in WALL_ORDER
        },
    }


def calculate_policy3_foundation_metrics(
    archseed_json: dict[str, Any] | None,
    *,
    validation_status: str,
) -> dict[str, Any]:
    result = {
        "candidate_quality_metrics_schema_version": (
            CANDIDATE_QUALITY_METRICS_SCHEMA_VERSION
        ),
        "geometry_quality_metrics_schema_version": (
            GEOMETRY_QUALITY_METRICS_SCHEMA_VERSION
        ),
        "footprint_quality_metrics_schema_version": (
            FOOTPRINT_QUALITY_METRICS_SCHEMA_VERSION
        ),
        "calculation_status": "NOT_CALCULATED",
        "footprint": _empty_footprint("NOT_CALCULATED"),
        "opening_assignment": _empty_openings("NOT_CALCULATED"),
        "missing_fields": [],
        "warnings": [],
    }
    if validation_status != "VALID":
        result["warnings"] = [
            _warning(
                "CANDIDATE_NOT_VALID",
                "Policy 3 foundation metrics require a VALID candidate.",
            )
        ]
        return result
    if not isinstance(archseed_json, dict):
        result["missing_fields"] = ["$"]
        result["warnings"] = [
            _warning("CANDIDATE_UNAVAILABLE", "Candidate JSON is unavailable.")
        ]
        return result
    building = archseed_json.get("building")
    if not isinstance(building, dict):
        result["missing_fields"] = ["$.building"]
        result["warnings"] = [
            _warning("BUILDING_UNAVAILABLE", "$.building is unavailable.")
        ]
        return result

    missing_fields: list[str] = []
    warnings: list[dict[str, str]] = []

    footprint = building.get("footprint")
    width = depth = None
    if isinstance(footprint, dict):
        width = _number(footprint.get("width"))
        depth = _number(footprint.get("depth"))
    if width is None or width <= 0:
        missing_fields.append("$.building.footprint.width")
    if depth is None or depth <= 0:
        missing_fields.append("$.building.footprint.depth")
    if width is None or depth is None or width <= 0 or depth <= 0:
        warning_code = (
            "FOOTPRINT_GEOMETRY_DEGENERATE"
            if (
                width is not None
                and depth is not None
                and (width <= 0 or depth <= 0)
            )
            else "FOOTPRINT_GEOMETRY_UNAVAILABLE"
        )
        warnings.append(
            _warning(
                warning_code,
                "Positive finite footprint width and depth are required.",
            )
        )
        footprint_metrics = _empty_footprint("NOT_CALCULATED")
    else:
        area = width * depth
        perimeter = 2.0 * (width + depth)
        aspect_ratio = max(width, depth) / min(width, depth)
        footprint_metrics = {
            "calculation_status": "COMPLETE",
            "footprint_perimeter_mm": perimeter,
            "perimeter_to_area_ratio_per_mm": perimeter / area,
            "normalized_compactness": 4.0 * math.pi * area / (perimeter**2),
            "footprint_aspect_deviation": abs(math.log(aspect_ratio)),
            "aspect_deviation_formula": (
                "abs(log(max(width, depth) / min(width, depth)))"
            ),
        }

    openings = building.get("openings", [])
    levels_value = building.get("levels")
    levels = levels_value if isinstance(levels_value, list) else []
    if not isinstance(openings, list):
        missing_fields.append("$.building.openings")
        warnings.append(
            _warning(
                "OPENING_GEOMETRY_INCOMPLETE",
                "$.building.openings is not an array.",
            )
        )
        opening_metrics = _empty_openings("NOT_CALCULATED")
    else:
        complete = supported = resolved = 0
        counts = {wall: 0 for wall in WALL_ORDER}
        nominal_widths = {wall: 0.0 for wall in WALL_ORDER}
        for index, opening in enumerate(openings):
            path = f"$.building.openings[{index}]"
            if not isinstance(opening, dict):
                missing_fields.append(path)
                continue
            opening_type = opening.get("type")
            offset = _number(opening.get("offset_mm"))
            opening_width = _number(opening.get("width_mm"))
            opening_height = _number(opening.get("height_mm"))
            default_sill = (
                DEFAULT_WINDOW_SILL_HEIGHT_MM
                if opening_type == "window"
                else 0
            )
            sill = _number(opening.get("sill_height_mm", default_sill))
            geometry_complete = (
                opening_type in ("window", "door")
                and offset is not None
                and offset >= 0
                and opening_width is not None
                and opening_width > 0
                and opening_height is not None
                and opening_height > 0
                and sill is not None
                and sill >= 0
            )
            complete += int(geometry_complete)
            if not geometry_complete:
                missing_fields.append(f"{path}.geometry")

            wall = opening.get("wall")
            wall_supported = wall in WALL_ORDER
            supported += int(wall_supported)
            if wall_supported:
                counts[wall] += 1
                if opening_width is not None and opening_width > 0:
                    nominal_widths[wall] += opening_width
            else:
                missing_fields.append(f"{path}.wall")

            level_resolved = _level_resolves(opening.get("level"), levels)
            resolved += int(level_resolved)
            if not level_resolved:
                missing_fields.append(f"{path}.level")

        opening_count = len(openings)
        incomplete = opening_count - complete
        unsupported = opening_count - supported
        unresolved = opening_count - resolved
        if incomplete:
            warnings.append(
                _warning(
                    "OPENING_GEOMETRY_INCOMPLETE",
                    f"{incomplete} opening geometry record(s) are incomplete.",
                )
            )
        if unsupported:
            warnings.append(
                _warning(
                    "UNSUPPORTED_WALL_REFERENCE",
                    f"{unsupported} opening wall reference(s) are unsupported.",
                )
            )
        if unresolved:
            warnings.append(
                _warning(
                    "UNRESOLVED_LEVEL_REFERENCE",
                    f"{unresolved} opening level reference(s) are unresolved.",
                )
            )
        status = (
            "COMPLETE"
            if incomplete == 0 and unsupported == 0 and unresolved == 0
            else "PARTIAL"
        )
        denominator = opening_count if opening_count else 1
        opening_metrics = {
            "calculation_status": status,
            "opening_count": opening_count,
            "opening_geometry_complete_count": complete,
            "opening_geometry_incomplete_count": incomplete,
            "opening_geometry_completeness_ratio": (
                complete / denominator if opening_count else 1.0
            ),
            "supported_wall_reference_count": supported,
            "unsupported_wall_reference_count": unsupported,
            "wall_assignment_coverage_ratio": (
                supported / denominator if opening_count else 1.0
            ),
            "level_reference_resolved_count": resolved,
            "level_reference_unresolved_count": unresolved,
            "level_reference_coverage_ratio": (
                resolved / denominator if opening_count else 1.0
            ),
            "opening_count_by_wall": counts,
            "opening_nominal_width_by_wall_mm": nominal_widths,
        }

    statuses = {
        footprint_metrics["calculation_status"],
        opening_metrics["calculation_status"],
    }
    if statuses == {"COMPLETE"}:
        overall_status = "COMPLETE"
    elif statuses == {"NOT_CALCULATED"}:
        overall_status = "NOT_CALCULATED"
    else:
        overall_status = "PARTIAL"

    result.update(
        {
            "calculation_status": overall_status,
            "footprint": footprint_metrics,
            "opening_assignment": opening_metrics,
            "missing_fields": sorted(set(missing_fields)),
            "warnings": warnings,
        }
    )
    return result
