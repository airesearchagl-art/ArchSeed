from __future__ import annotations

import math
import statistics
from itertools import combinations
from typing import Any

try:
    from tools.candidate_opening_quality import LENGTH_TOLERANCE_MM, WALL_ORDER
    from tools.validate_archseed import (
        DEFAULT_SLAB_THICKNESS_MM,
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
    )
except ModuleNotFoundError:
    from candidate_opening_quality import LENGTH_TOLERANCE_MM, WALL_ORDER
    from validate_archseed import (
        DEFAULT_SLAB_THICKNESS_MM,
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
    )


CANDIDATE_DIFFERENTIATION_METRICS_SCHEMA_VERSION = "1.0"
EDGE_NEAR_THRESHOLD_RATIO = 0.05
COMPONENT_ORDER = (
    "position",
    "spacing",
    "dimensions",
    "vertical_placement",
    "wall_coverage",
    "collision_normalization",
)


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


def _wall_span(wall: Any, width: float | None, depth: float | None) -> float | None:
    if wall in ("north", "south"):
        return width if width is not None and width > 0 else None
    if wall in ("east", "west"):
        return depth if depth is not None and depth > 0 else None
    return None


def _status(calculated: int, total: int) -> str:
    if total == 0 or calculated == total:
        return "COMPLETE"
    return "NOT_CALCULATED" if calculated == 0 else "PARTIAL"


def _stats(values: list[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "minimum": min(values) if values else None,
        "maximum": max(values) if values else None,
        "mean": statistics.fmean(values) if values else None,
        "median": statistics.median(values) if values else None,
        "population_variance": statistics.pvariance(values) if values else None,
    }


def _coefficient_of_variation(values: list[float]) -> float | None:
    if not values:
        return None
    mean = statistics.fmean(values)
    return statistics.pstdev(values) / mean if mean > 0 else None


def _gini(values: list[float]) -> float | None:
    total = sum(values)
    if total <= 0:
        return None
    pair_difference = sum(abs(left - right) for left in values for right in values)
    return pair_difference / (2.0 * len(values) * total)


def _warning(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _parse_openings(
    openings: list[Any],
    levels: list[Any],
    width: float | None,
    depth: float | None,
) -> list[dict[str, Any]]:
    parsed = []
    for index, value in enumerate(openings):
        opening = value if isinstance(value, dict) else {}
        opening_type = opening.get("type")
        wall = opening.get("wall")
        sill_default = (
            DEFAULT_WINDOW_SILL_HEIGHT_MM
            if opening_type == "window"
            else 0 if opening_type == "door" else None
        )
        parsed.append(
            {
                "source_index": index,
                "type": opening_type if opening_type in ("window", "door") else None,
                "wall": wall if wall in WALL_ORDER else None,
                "level_index": _level_index(opening.get("level"), levels),
                "offset_mm": _number(opening.get("offset_mm")),
                "width_mm": _number(opening.get("width_mm")),
                "height_mm": _number(opening.get("height_mm")),
                "sill_height_mm": _number(
                    opening.get("sill_height_mm", sill_default)
                ),
                "wall_span_mm": _wall_span(wall, width, depth),
            }
        )
    return parsed


def _position_metrics(parsed: list[dict[str, Any]]) -> tuple[dict, list[str], list[dict]]:
    rows = []
    missing = []
    warnings = []
    for item in parsed:
        offset = item["offset_mm"]
        width = item["width_mm"]
        span = item["wall_span_mm"]
        if offset is None or width is None or width <= 0 or span is None:
            missing.append(f"$.building.openings[{item['source_index']}].position")
            continue
        start = offset / span
        end = (offset + width) / span
        center = (offset + width / 2.0) / span
        start_clearance = start
        end_clearance = 1.0 - end
        rows.append(
            {
                "source_index": item["source_index"],
                "normalized_start_position": start,
                "normalized_end_position": end,
                "normalized_center_position": center,
                "edge_clearance_start_ratio": start_clearance,
                "edge_clearance_end_ratio": end_clearance,
                "minimum_edge_clearance_ratio": min(start_clearance, end_clearance),
            }
        )
    centers = [row["normalized_center_position"] for row in rows]
    clearances = [row["minimum_edge_clearance_ratio"] for row in rows]
    edge_near_count = sum(value < EDGE_NEAR_THRESHOLD_RATIO for value in clearances)
    overflow_count = sum(
        row["normalized_start_position"] < 0
        or row["normalized_end_position"] > 1
        for row in rows
    )
    if missing:
        warnings.append(_warning("OPENING_POSITION_UNAVAILABLE", "Some opening positions could not be normalized."))
    if overflow_count:
        warnings.append(_warning("OPENING_EDGE_OVERFLOW_OBSERVED", "One or more openings extend beyond their wall span."))
    return (
        {
            "calculation_status": _status(len(rows), len(parsed)),
            "analyzed_opening_count": len(rows),
            "opening_positions": rows,
            "normalized_center_position_min": min(centers) if centers else None,
            "normalized_center_position_max": max(centers) if centers else None,
            "normalized_center_position_mean": statistics.fmean(centers) if centers else None,
            "normalized_center_position_median": statistics.median(centers) if centers else None,
            "normalized_center_position_variance": statistics.pvariance(centers) if centers else None,
            "minimum_edge_clearance_ratio": min(clearances) if clearances else None,
            "mean_edge_clearance_ratio": statistics.fmean(clearances) if clearances else None,
            "edge_near_threshold_ratio": EDGE_NEAR_THRESHOLD_RATIO,
            "edge_near_opening_count": edge_near_count,
            "edge_overflow_opening_count": overflow_count,
        },
        missing,
        warnings,
    )


def _spacing_metrics(parsed: list[dict[str, Any]]) -> tuple[dict, list[str], list[dict]]:
    groups: dict[tuple[int, str], list[dict[str, Any]]] = {}
    missing = []
    for item in parsed:
        if (
            item["level_index"] is None
            or item["wall"] is None
            or item["offset_mm"] is None
            or item["width_mm"] is None
            or item["width_mm"] <= 0
            or item["wall_span_mm"] is None
        ):
            missing.append(f"$.building.openings[{item['source_index']}].spacing")
            continue
        groups.setdefault((item["level_index"], item["wall"]), []).append(item)
    gaps = []
    normalized = []
    distributions = []
    for level_index, wall in sorted(groups, key=lambda key: (key[0], WALL_ORDER.index(key[1]))):
        items = sorted(groups[(level_index, wall)], key=lambda item: (item["offset_mm"], item["source_index"]))
        wall_gaps = []
        for left, right in zip(items, items[1:]):
            gap = right["offset_mm"] - (left["offset_mm"] + left["width_mm"])
            gaps.append(gap)
            normalized.append(gap / left["wall_span_mm"])
            wall_gaps.append(gap)
        distributions.append({"level_index": level_index, "wall": wall, "gaps_mm": wall_gaps})
    warnings = []
    if missing:
        warnings.append(_warning("OPENING_SPACING_PARTIALLY_CALCULATED", "Some openings could not participate in spacing calculations."))
    return (
        {
            "calculation_status": _status(len(parsed) - len(missing), len(parsed)),
            "adjacent_gap_count": len(gaps),
            "adjacent_gap_min_mm": min(gaps) if gaps else None,
            "adjacent_gap_max_mm": max(gaps) if gaps else None,
            "adjacent_gap_mean_mm": statistics.fmean(gaps) if gaps else None,
            "adjacent_gap_median_mm": statistics.median(gaps) if gaps else None,
            "adjacent_gap_variance_mm2": statistics.pvariance(gaps) if gaps else None,
            "normalized_gap_min": min(normalized) if normalized else None,
            "normalized_gap_mean": statistics.fmean(normalized) if normalized else None,
            "normalized_gap_variance": statistics.pvariance(normalized) if normalized else None,
            "negative_gap_count": sum(value < -LENGTH_TOLERANCE_MM for value in gaps),
            "zero_gap_count": sum(abs(value) <= LENGTH_TOLERANCE_MM for value in gaps),
            "positive_gap_count": sum(value > LENGTH_TOLERANCE_MM for value in gaps),
            "wall_gap_distribution": distributions,
        },
        missing,
        warnings,
    )


def _dimension_metrics(parsed: list[dict[str, Any]]) -> tuple[dict, list[str], list[dict]]:
    valid = [item for item in parsed if item["width_mm"] is not None and item["width_mm"] > 0 and item["height_mm"] is not None and item["height_mm"] > 0]
    missing = [f"$.building.openings[{item['source_index']}].dimensions" for item in parsed if item not in valid]
    widths = [item["width_mm"] for item in valid]
    heights = [item["height_mm"] for item in valid]
    areas = [item["width_mm"] * item["height_mm"] for item in valid]
    warnings = [_warning("OPENING_DIMENSIONS_INCOMPLETE", "Some opening dimensions were unavailable or non-positive.")] if missing else []
    return (
        {
            "calculation_status": _status(len(valid), len(parsed)),
            "analyzed_opening_count": len(valid),
            "width_mm": _stats(widths),
            "height_mm": _stats(heights),
            "area_mm2": _stats(areas),
            "width_coefficient_of_variation": _coefficient_of_variation(widths),
            "height_coefficient_of_variation": _coefficient_of_variation(heights),
            "area_coefficient_of_variation": _coefficient_of_variation(areas),
            "unique_width_count": len(set(widths)),
            "unique_height_count": len(set(heights)),
            "unique_area_count": len(set(areas)),
        },
        missing,
        warnings,
    )


def _vertical_metrics(parsed: list[dict[str, Any]], levels: list[Any], slab: float | None) -> tuple[dict, list[str], list[dict]]:
    sills = []
    centers = []
    tops = []
    missing = []
    below = overflow = 0
    for item in parsed:
        level_index = item["level_index"]
        level_height = None
        if level_index is not None and isinstance(levels[level_index], dict):
            level_height = _number(levels[level_index].get("height"))
        clear_height = level_height - slab if level_height is not None and slab is not None else None
        if item["sill_height_mm"] is None or item["height_mm"] is None or item["height_mm"] <= 0 or clear_height is None or clear_height <= 0:
            missing.append(f"$.building.openings[{item['source_index']}].vertical_placement")
            continue
        sill_ratio = item["sill_height_mm"] / clear_height
        top_ratio = (item["sill_height_mm"] + item["height_mm"]) / clear_height
        center_ratio = (item["sill_height_mm"] + item["height_mm"] / 2.0) / clear_height
        sills.append(sill_ratio)
        tops.append(top_ratio)
        centers.append(center_ratio)
        below += int(item["sill_height_mm"] < 0)
        overflow += int(item["sill_height_mm"] + item["height_mm"] > clear_height)
    warnings = []
    if missing:
        warnings.append(_warning("OPENING_VERTICAL_PLACEMENT_UNAVAILABLE", "Some opening vertical placements could not be normalized."))
    if below or overflow:
        warnings.append(_warning("OPENING_EDGE_OVERFLOW_OBSERVED", "One or more openings extend below or above the generated wall."))
    return (
        {
            "calculation_status": _status(len(sills), len(parsed)),
            "analyzed_opening_count": len(sills),
            "sill_ratio_min": min(sills) if sills else None,
            "sill_ratio_max": max(sills) if sills else None,
            "sill_ratio_mean": statistics.fmean(sills) if sills else None,
            "sill_ratio_variance": statistics.pvariance(sills) if sills else None,
            "normalized_top_ratio_min": min(tops) if tops else None,
            "normalized_top_ratio_max": max(tops) if tops else None,
            "vertical_center_ratio_mean": statistics.fmean(centers) if centers else None,
            "vertical_center_ratio_variance": statistics.pvariance(centers) if centers else None,
            "top_overflow_count": overflow,
            "below_base_count": below,
        },
        missing,
        warnings,
    )


def _wall_coverage_metrics(parsed: list[dict[str, Any]], width: float | None, depth: float | None, level_count: int) -> tuple[dict, list[str], list[dict]]:
    widths = {wall: 0.0 for wall in WALL_ORDER}
    missing = []
    for item in parsed:
        if item["wall"] is None or item["width_mm"] is None or item["width_mm"] <= 0:
            missing.append(f"$.building.openings[{item['source_index']}].wall_coverage")
            continue
        widths[item["wall"]] += item["width_mm"]
    spans = {wall: _wall_span(wall, width, depth) for wall in WALL_ORDER}
    if level_count <= 0 or any(span is None for span in spans.values()):
        coverage = {wall: None for wall in WALL_ORDER}
        values = []
        missing.append("$.building.footprint_or_levels")
    else:
        coverage = {wall: widths[wall] / (spans[wall] * level_count) for wall in WALL_ORDER}
        values = list(coverage.values())
    warnings = [_warning("OPENING_POSITION_UNAVAILABLE", "Wall coverage could not be calculated for all openings.")] if missing else []
    return (
        {
            "calculation_status": "NOT_CALCULATED" if not values else _status(len(parsed) - sum("openings" in path for path in missing), len(parsed)),
            "nominal_width_coverage_by_wall": coverage,
            "coverage_min": min(values) if values else None,
            "coverage_max": max(values) if values else None,
            "coverage_mean": statistics.fmean(values) if values else None,
            "coverage_variance": statistics.pvariance(values) if values else None,
            "coverage_range": max(values) - min(values) if values else None,
            "coverage_gini": _gini(values),
            "nonzero_coverage_wall_count": sum(value > 0 for value in values),
            "covered_wall_ratio": sum(value > 0 for value in values) / len(WALL_ORDER) if values else None,
            "maximum_wall_coverage_ratio": max(values) if values else None,
        },
        missing,
        warnings,
    )


def _intersection_area(left: dict[str, Any], right: dict[str, Any]) -> float:
    if left["level_index"] != right["level_index"] or left["wall"] != right["wall"]:
        return 0.0
    horizontal = min(left["offset_mm"] + left["width_mm"], right["offset_mm"] + right["width_mm"]) - max(left["offset_mm"], right["offset_mm"])
    vertical = min(left["sill_height_mm"] + left["height_mm"], right["sill_height_mm"] + right["height_mm"]) - max(left["sill_height_mm"], right["sill_height_mm"])
    return horizontal * vertical if horizontal > LENGTH_TOLERANCE_MM and vertical > LENGTH_TOLERANCE_MM else 0.0


def _same_opening(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return left["level_index"] == right["level_index"] and left["wall"] == right["wall"] and left["type"] == right["type"] and all(abs(left[key] - right[key]) <= LENGTH_TOLERANCE_MM for key in ("offset_mm", "width_mm", "height_mm", "sill_height_mm"))


def _collision_metrics(parsed: list[dict[str, Any]]) -> tuple[dict, list[str], list[dict]]:
    valid = [item for item in parsed if item["wall"] is not None and item["level_index"] is not None and item["type"] is not None and item["offset_mm"] is not None and item["width_mm"] is not None and item["width_mm"] > 0 and item["height_mm"] is not None and item["height_mm"] > 0 and item["sill_height_mm"] is not None and item["sill_height_mm"] >= 0]
    missing = [f"$.building.openings[{item['source_index']}].collision_normalization" for item in parsed if item not in valid]
    duplicate = overlap = 0
    overlap_area = 0.0
    affected: set[int] = set()
    for left, right in combinations(valid, 2):
        if _same_opening(left, right):
            duplicate += 1
            affected.update((left["source_index"], right["source_index"]))
            continue
        area = _intersection_area(left, right)
        if area > 0:
            overlap += 1
            overlap_area += area
            affected.update((left["source_index"], right["source_index"]))
    possible_pairs = len(valid) * (len(valid) - 1) // 2
    total_area = sum(item["width_mm"] * item["height_mm"] for item in valid)
    components = [
        overlap_area / total_area if total_area > 0 else None,
        overlap / possible_pairs if possible_pairs else None,
        duplicate / possible_pairs if possible_pairs else None,
        len(affected) / len(valid) if valid else None,
    ]
    finite_components = [min(1.0, max(0.0, value)) for value in components if value is not None]
    warnings = [_warning("NORMALIZED_COLLISION_SEVERITY_UNAVAILABLE", "Some openings could not participate in normalized collision calculations.")] if missing else []
    return (
        {
            "calculation_status": _status(len(valid), len(parsed)),
            "analyzed_opening_count": len(valid),
            "possible_unordered_pair_count": possible_pairs,
            "total_nominal_opening_area_mm2": total_area,
            "exact_duplicate_pair_count": duplicate,
            "overlapping_pair_count": overlap,
            "affected_opening_count": len(affected),
            "overlap_area_to_total_opening_area_ratio": components[0],
            "overlap_pair_ratio": components[1],
            "duplicate_pair_ratio": components[2],
            "affected_opening_ratio": components[3],
            "collision_severity_index_diagnostic": statistics.fmean(finite_components) if finite_components else None,
            "collision_severity_formula": "mean(clamp(overlap_area_ratio, overlap_pair_ratio, duplicate_pair_ratio, affected_opening_ratio), 0, 1)",
            "diagnostic_only": True,
        },
        missing,
        warnings,
    )


def calculate_candidate_differentiation_metrics(
    archseed_json: dict[str, Any] | None,
    *,
    validation_status: str,
) -> dict[str, Any]:
    result = {
        "candidate_differentiation_metrics_schema_version": CANDIDATE_DIFFERENTIATION_METRICS_SCHEMA_VERSION,
        "calculation_status": "NOT_CALCULATED",
        "components": {},
        "missing_fields": {name: [] for name in COMPONENT_ORDER},
        "warnings": [],
        "geometry_comparison_tolerance": LENGTH_TOLERANCE_MM,
        "geometry_comparison_tolerance_unit": "mm",
        "score_connected": False,
        "selection_connected": False,
        "ranking_connected": False,
    }
    if validation_status != "VALID":
        result["warnings"] = [_warning("CANDIDATE_NOT_VALID", "Differentiation metrics require a VALID candidate.")]
        return result
    building = archseed_json.get("building") if isinstance(archseed_json, dict) else None
    if not isinstance(building, dict):
        result["warnings"] = [_warning("CANDIDATE_UNAVAILABLE", "$.building is unavailable.")]
        return result
    footprint = building.get("footprint")
    width = _number(footprint.get("width")) if isinstance(footprint, dict) else None
    depth = _number(footprint.get("depth")) if isinstance(footprint, dict) else None
    levels_value = building.get("levels")
    levels = levels_value if isinstance(levels_value, list) else []
    slab = _number(building.get("slabThickness", DEFAULT_SLAB_THICKNESS_MM))
    openings_value = building.get("openings", [])
    if not isinstance(openings_value, list):
        result["warnings"] = [_warning("OPENINGS_NOT_ARRAY", "$.building.openings is not an array.")]
        return result
    parsed = _parse_openings(openings_value, levels, width, depth)
    builders = {
        "position": lambda: _position_metrics(parsed),
        "spacing": lambda: _spacing_metrics(parsed),
        "dimensions": lambda: _dimension_metrics(parsed),
        "vertical_placement": lambda: _vertical_metrics(parsed, levels, slab),
        "wall_coverage": lambda: _wall_coverage_metrics(parsed, width, depth, len(levels)),
        "collision_normalization": lambda: _collision_metrics(parsed),
    }
    warnings = []
    statuses = []
    for name in COMPONENT_ORDER:
        component, missing, component_warnings = builders[name]()
        result["components"][name] = component
        result["missing_fields"][name] = sorted(set(missing))
        statuses.append(component["calculation_status"])
        warnings.extend(component_warnings)
    if all(status == "COMPLETE" for status in statuses):
        result["calculation_status"] = "COMPLETE"
    elif all(status == "NOT_CALCULATED" for status in statuses):
        result["calculation_status"] = "NOT_CALCULATED"
    else:
        result["calculation_status"] = "PARTIAL"
    result["warnings"] = sorted(
        { (item["code"], item["message"]): item for item in warnings }.values(),
        key=lambda item: (item["code"], item["message"]),
    )
    return result
