from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable

try:
    from tools.validate_archseed import (
        DEFAULT_SLAB_THICKNESS_MM,
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
    )
except ModuleNotFoundError:
    from validate_archseed import (
        DEFAULT_SLAB_THICKNESS_MM,
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
    )


PROTOTYPE_VERSION = "0.1"
LENGTH_TOLERANCE_MM = 0.001
WALL_ORDER = ("north", "south", "east", "west")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= LENGTH_TOLERANCE_MM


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


def _wall_span(wall: str, width: float, depth: float) -> float | None:
    if wall in ("north", "south"):
        return width
    if wall in ("east", "west"):
        return depth
    return None


def _gini(values: list[float]) -> float | None:
    total = sum(values)
    if not values or total <= 0:
        return None
    pair_difference = sum(abs(left - right) for left in values for right in values)
    return pair_difference / (2.0 * len(values) * total)


def _normalized_entropy(values: list[float]) -> float | None:
    total = sum(values)
    if not values or total <= 0 or len(values) <= 1:
        return None
    probabilities = [value / total for value in values if value > 0]
    entropy = -sum(value * math.log(value) for value in probabilities)
    return entropy / math.log(len(values))


def _metric(status: str, values: dict[str, Any], warnings: Iterable[str] = ()) -> dict:
    return {
        "status": status,
        **values,
        "warnings": sorted(set(warnings)),
    }


def _parse_openings(
    building: dict[str, Any],
    width: float,
    depth: float,
    levels: list[Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    openings = building.get("openings", [])
    if not isinstance(openings, list):
        return [], ["$.building.openings is not an array."]

    parsed: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, opening in enumerate(openings):
        path = f"$.building.openings[{index}]"
        if not isinstance(opening, dict):
            warnings.append(f"{path} is not an object.")
            continue
        opening_type = opening.get("type")
        wall = opening.get("wall")
        level_index = _level_index(opening.get("level"), levels)
        offset = _number(opening.get("offset_mm"))
        opening_width = _number(opening.get("width_mm"))
        opening_height = _number(opening.get("height_mm"))
        default_sill = (
            DEFAULT_WINDOW_SILL_HEIGHT_MM if opening_type == "window" else 0
        )
        sill = _number(opening.get("sill_height_mm", default_sill))
        span = _wall_span(wall, width, depth) if isinstance(wall, str) else None

        missing = []
        if opening_type not in ("window", "door"):
            missing.append("type")
        if wall not in WALL_ORDER:
            missing.append("wall")
        if level_index is None:
            missing.append("level")
        if offset is None:
            missing.append("offset_mm")
        if opening_width is None or opening_width <= 0:
            missing.append("width_mm")
        if opening_height is None or opening_height <= 0:
            missing.append("height_mm")
        if sill is None or sill < 0:
            missing.append("sill_height_mm")
        if span is None or span <= 0:
            missing.append("wall_span")
        if missing:
            warnings.append(f"{path} cannot be analyzed: {', '.join(sorted(missing))}.")
            continue

        parsed.append(
            {
                "source_index": index,
                "type": opening_type,
                "wall": wall,
                "level_index": level_index,
                "offset_mm": offset,
                "width_mm": opening_width,
                "height_mm": opening_height,
                "sill_height_mm": sill,
                "wall_span_mm": span,
            }
        )
    return parsed, warnings


def _footprint_metrics(building: dict[str, Any]) -> tuple[dict, float | None, float | None]:
    footprint = building.get("footprint")
    width = depth = None
    if isinstance(footprint, dict):
        width = _number(footprint.get("width"))
        depth = _number(footprint.get("depth"))
    if width is None or depth is None or width <= 0 or depth <= 0:
        return (
            _metric(
                "NOT_CALCULATED",
                {
                    "area_mm2": None,
                    "perimeter_mm": None,
                    "compactness_4pi_a_over_p2": None,
                    "area_perimeter_squared": None,
                    "bounding_box_fill_ratio": None,
                },
                ["Positive rectangular footprint width and depth are required."],
            ),
            width,
            depth,
        )

    area = width * depth
    perimeter = 2.0 * (width + depth)
    return (
        _metric(
            "COMPLETE",
            {
                "area_mm2": area,
                "perimeter_mm": perimeter,
                "compactness_4pi_a_over_p2": 4.0 * math.pi * area / perimeter**2,
                "area_perimeter_squared": area / perimeter**2,
                "bounding_box_fill_ratio": 1.0,
            },
        ),
        width,
        depth,
    )


def _distribution_metrics(
    parsed: list[dict[str, Any]],
    opening_count: int,
    width: float,
    depth: float,
    level_count: int,
    parse_warnings: list[str],
) -> dict:
    counts = {wall: 0 for wall in WALL_ORDER}
    widths = {wall: 0.0 for wall in WALL_ORDER}
    for opening in parsed:
        counts[opening["wall"]] += 1
        widths[opening["wall"]] += opening["width_mm"]

    available_lengths = {
        wall: _wall_span(wall, width, depth) * level_count for wall in WALL_ORDER
    }
    count_density = {
        wall: counts[wall] / available_lengths[wall] for wall in WALL_ORDER
    }
    nominal_coverage = {
        wall: widths[wall] / available_lengths[wall] for wall in WALL_ORDER
    }
    used_count = len(parsed)
    status = "COMPLETE" if used_count == opening_count else "PARTIAL"
    if opening_count == 0:
        concentration = entropy = gini = None
    else:
        concentration = max(counts.values()) / used_count if used_count else None
        entropy = _normalized_entropy([float(counts[wall]) for wall in WALL_ORDER])
        gini = _gini([float(counts[wall]) for wall in WALL_ORDER])
    return _metric(
        status,
        {
            "opening_count": opening_count,
            "analyzed_opening_count": used_count,
            "wall_counts": counts,
            "wall_count_density_per_mm": count_density,
            "wall_nominal_width_coverage_ratio": nominal_coverage,
            "maximum_wall_concentration_ratio": concentration,
            "normalized_shannon_entropy": entropy,
            "gini_coefficient": gini,
        },
        parse_warnings,
    )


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
    horizontal = max(
        0.0,
        min(
            left["offset_mm"] + left["width_mm"],
            right["offset_mm"] + right["width_mm"],
        )
        - max(left["offset_mm"], right["offset_mm"]),
    )
    vertical = max(
        0.0,
        min(
            left["sill_height_mm"] + left["height_mm"],
            right["sill_height_mm"] + right["height_mm"],
        )
        - max(left["sill_height_mm"], right["sill_height_mm"]),
    )
    return horizontal * vertical


def _collision_metrics(
    parsed: list[dict[str, Any]],
    opening_count: int,
    parse_warnings: list[str],
) -> dict:
    duplicate_pairs = 0
    overlap_pairs = 0
    intersecting_pairs = 0
    total_overlap_area = 0.0
    maximum_overlap_ratio = 0.0
    for left, right in combinations(parsed, 2):
        duplicate = _same_opening(left, right)
        intersection = _intersection_area(left, right)
        if duplicate:
            duplicate_pairs += 1
            if intersection > LENGTH_TOLERANCE_MM**2:
                intersecting_pairs += 1
            continue
        if intersection > LENGTH_TOLERANCE_MM**2:
            intersecting_pairs += 1
            overlap_pairs += 1
            total_overlap_area += intersection
            smaller_area = min(
                left["width_mm"] * left["height_mm"],
                right["width_mm"] * right["height_mm"],
            )
            if smaller_area > 0:
                maximum_overlap_ratio = max(
                    maximum_overlap_ratio, intersection / smaller_area
                )
    status = "COMPLETE" if len(parsed) == opening_count else "PARTIAL"
    return _metric(
        status,
        {
            "exact_duplicate_pair_count": duplicate_pairs,
            "overlap_pair_count_excluding_duplicates": overlap_pairs,
            "intersecting_pair_count": intersecting_pairs,
            "total_overlap_area_mm2": total_overlap_area,
            "maximum_pair_overlap_ratio": maximum_overlap_ratio,
        },
        parse_warnings,
    )


def _bounds_metrics(
    parsed: list[dict[str, Any]],
    opening_count: int,
    levels: list[Any],
    slab_thickness: float | None,
    parse_warnings: list[str],
) -> dict:
    within = 0
    out_of_bounds = 0
    unknown = opening_count - len(parsed)
    maximum_overflow = 0.0
    overflow_total = 0.0
    nominal_size_total = 0.0
    warnings = list(parse_warnings)
    for opening in parsed:
        level = levels[opening["level_index"]]
        level_height = _number(level.get("height")) if isinstance(level, dict) else None
        if level_height is None or slab_thickness is None:
            unknown += 1
            warnings.append(
                f"Opening {opening['source_index']} lacks usable wall height data."
            )
            continue
        wall_height = level_height - slab_thickness
        overflows = (
            max(0.0, -opening["offset_mm"]),
            max(
                0.0,
                opening["offset_mm"]
                + opening["width_mm"]
                - opening["wall_span_mm"],
            ),
            max(0.0, -opening["sill_height_mm"]),
            max(
                0.0,
                opening["sill_height_mm"] + opening["height_mm"] - wall_height,
            ),
        )
        opening_overflow = sum(overflows)
        nominal_size_total += opening["width_mm"] + opening["height_mm"]
        if max(overflows) <= LENGTH_TOLERANCE_MM:
            within += 1
        else:
            out_of_bounds += 1
            overflow_total += opening_overflow
            maximum_overflow = max(maximum_overflow, max(overflows))
    status = "COMPLETE" if unknown == 0 else "PARTIAL"
    ratio = overflow_total / nominal_size_total if nominal_size_total > 0 else None
    return _metric(
        status,
        {
            "within_bounds_count": within,
            "out_of_bounds_count": out_of_bounds,
            "unknown_count": unknown,
            "maximum_overflow_mm": maximum_overflow,
            "total_overflow_mm": overflow_total,
            "overflow_to_nominal_size_ratio": ratio,
        },
        warnings,
    )


def _level_metrics(building: dict[str, Any], levels: list[Any]) -> tuple[dict, dict]:
    openings = building.get("openings", [])
    if not isinstance(openings, list):
        reference = _metric(
            "NOT_CALCULATED",
            {"resolved_count": 0, "unknown_count": 0, "resolution_ratio": None},
            ["$.building.openings is not an array."],
        )
    else:
        resolved = sum(
            isinstance(opening, dict)
            and _level_index(opening.get("level"), levels) is not None
            for opening in openings
        )
        unknown = len(openings) - resolved
        reference = _metric(
            "COMPLETE" if unknown == 0 else "PARTIAL",
            {
                "resolved_count": resolved,
                "unknown_count": unknown,
                "resolution_ratio": resolved / len(openings) if openings else None,
            },
            (
                ["Some opening level references could not be resolved."]
                if unknown
                else []
            ),
        )
    wall_consistency = _metric(
        "NOT_CALCULATED",
        {
            "match_count": None,
            "mismatch_count": None,
            "unknown_count": None,
            "consistency_ratio": None,
        },
        [
            "Current ArchSeed v0.1 JSON has no independent wall-level record; "
            "wall/opening level mismatch must not be inferred."
        ],
    )
    return reference, wall_consistency


def calculate_prototype_metrics(archseed_json: Any) -> dict[str, Any]:
    if not isinstance(archseed_json, dict):
        return {
            "prototype_version": PROTOTYPE_VERSION,
            "status": "NOT_CALCULATED",
            "metrics": {},
            "warnings": ["Input is not a JSON object."],
        }
    building = archseed_json.get("building")
    if not isinstance(building, dict):
        return {
            "prototype_version": PROTOTYPE_VERSION,
            "status": "NOT_CALCULATED",
            "metrics": {},
            "warnings": ["$.building is unavailable."],
        }

    footprint, width, depth = _footprint_metrics(building)
    levels_value = building.get("levels")
    levels = levels_value if isinstance(levels_value, list) else []
    openings_value = building.get("openings", [])
    opening_count = len(openings_value) if isinstance(openings_value, list) else 0
    slab_thickness = _number(
        building.get("slabThickness", DEFAULT_SLAB_THICKNESS_MM)
    )

    metrics: dict[str, Any] = {"footprint_geometry": footprint}
    warnings: list[str] = []
    if (
        width is None
        or depth is None
        or width <= 0
        or depth <= 0
        or not levels
    ):
        reason = "Positive rectangular footprint dimensions and levels are required."
        for name in (
            "opening_distribution",
            "opening_collisions",
            "opening_bounds",
        ):
            metrics[name] = _metric("NOT_CALCULATED", {}, [reason])
    else:
        parsed, parse_warnings = _parse_openings(
            building, width, depth, levels
        )
        metrics["opening_distribution"] = _distribution_metrics(
            parsed,
            opening_count,
            width,
            depth,
            len(levels),
            parse_warnings,
        )
        metrics["opening_collisions"] = _collision_metrics(
            parsed, opening_count, parse_warnings
        )
        metrics["opening_bounds"] = _bounds_metrics(
            parsed,
            opening_count,
            levels,
            slab_thickness,
            parse_warnings,
        )
    reference, wall_consistency = _level_metrics(building, levels)
    metrics["opening_level_reference"] = reference
    metrics["wall_opening_level_consistency"] = wall_consistency

    statuses = [metric["status"] for metric in metrics.values()]
    calculable = [status for status in statuses if status != "NOT_CALCULATED"]
    status = (
        "NOT_CALCULATED"
        if not calculable
        else "PARTIAL"
        if any(value != "COMPLETE" for value in statuses)
        else "COMPLETE"
    )
    for metric in metrics.values():
        warnings.extend(metric.get("warnings", []))
    return {
        "prototype_version": PROTOTYPE_VERSION,
        "status": status,
        "metrics": metrics,
        "warnings": sorted(set(warnings)),
    }


def _flatten_numbers(value: Any, prefix: str = "") -> dict[str, float]:
    flattened: dict[str, float] = {}
    if isinstance(value, dict):
        for key in sorted(value):
            child_prefix = f"{prefix}.{key}" if prefix else key
            flattened.update(_flatten_numbers(value[key], child_prefix))
    else:
        number = _number(value)
        if number is not None:
            flattened[prefix] = number
    return flattened


def summarize_results(records: list[dict[str, Any]]) -> dict[str, Any]:
    paths = sorted(
        {
            path
            for record in records
            for path in _flatten_numbers(record["result"]["metrics"])
        }
    )
    summaries: dict[str, Any] = {}
    sessions = sorted({record["session_id"] for record in records})
    for path in paths:
        values = [
            _flatten_numbers(record["result"]["metrics"]).get(path)
            for record in records
        ]
        calculated = [value for value in values if value is not None]
        session_unique: dict[str, int] = {}
        for session in sessions:
            session_values = {
                _flatten_numbers(record["result"]["metrics"]).get(path)
                for record in records
                if record["session_id"] == session
            }
            session_values.discard(None)
            session_unique[session] = len(session_values)
        summaries[path] = {
            "calculated_count": len(calculated),
            "missing_count": len(values) - len(calculated),
            "minimum": min(calculated) if calculated else None,
            "maximum": max(calculated) if calculated else None,
            "mean": statistics.fmean(calculated) if calculated else None,
            "median": statistics.median(calculated) if calculated else None,
            "population_variance": (
                statistics.pvariance(calculated) if calculated else None
            ),
            "unique_value_count": len(set(calculated)),
            "session_unique_value_count": session_unique,
        }
    return {
        "record_count": len(records),
        "session_count": len(sessions),
        "metric_statistics": summaries,
    }


def _safe_label(path: Path) -> str:
    return path.name


def _candidate_path(value: Any, session_path: Path) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if path.is_absolute():
        return path
    repository_root = Path(__file__).resolve().parents[1]
    repository_path = repository_root / path
    return repository_path if repository_path.exists() else session_path.parent / path


def analyze_path(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [], [
            f"{_safe_label(path)} could not be read as JSON "
            f"({type(exc).__name__})."
        ]
    if isinstance(value, dict) and isinstance(value.get("candidates"), list):
        records = []
        errors = []
        for position, candidate in enumerate(value["candidates"], start=1):
            if not isinstance(candidate, dict):
                errors.append(f"{_safe_label(path)} candidate {position} is malformed.")
                continue
            candidate_path = _candidate_path(
                candidate.get("json_path", candidate.get("candidate_json_path")), path
            )
            if candidate_path is None:
                errors.append(f"{_safe_label(path)} candidate {position} has no JSON path.")
                continue
            try:
                candidate_json = json.loads(candidate_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(
                    f"{_safe_label(path)} candidate {position} could not be read "
                    f"({type(exc).__name__})."
                )
                continue
            records.append(
                {
                    "session_id": path.stem,
                    "candidate_id": candidate.get("candidate_index", position),
                    "result": calculate_prototype_metrics(candidate_json),
                }
            )
        return records, errors
    return (
        [
            {
                "session_id": path.stem,
                "candidate_id": 1,
                "result": calculate_prototype_metrics(value),
            }
        ],
        [],
    )


def build_report(paths: list[Path]) -> tuple[dict[str, Any], int]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for path in paths:
        path_records, path_errors = analyze_path(path)
        records.extend(path_records)
        errors.extend(path_errors)
    report = {
        "prototype": "additional_candidate_quality_metrics",
        "prototype_version": PROTOTYPE_VERSION,
        "design_only": True,
        "input_file_count": len(paths),
        "records": records,
        "summary": summarize_results(records),
        "errors": sorted(errors),
    }
    if not records:
        return report, 1
    return report, 2 if errors else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only prototype for additional Candidate Quality Metrics."
    )
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report, exit_code = build_report(args.inputs)
    serialized = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
        print(f"WROTE PROTOTYPE REPORT: {args.output}")
    else:
        print(serialized)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
