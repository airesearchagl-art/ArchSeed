from __future__ import annotations

from itertools import combinations
from typing import Any

try:
    from tools.validate_archseed import (
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
        ValidationError,
        validate_archseed,
    )
except ModuleNotFoundError:
    from validate_archseed import (
        DEFAULT_WINDOW_SILL_HEIGHT_MM,
        ValidationError,
        validate_archseed,
    )


QUALITY_GROUND_TRUTH_SCHEMA_VERSION = "1.0"
LABELS = ("ACCEPT", "REVIEW", "REJECT")
SOURCES = ("synthetic_fixture", "offline_saved_candidate", "manual_review")
REVIEWER_TYPES = ("deterministic_fixture", "human", "hybrid")
EDGE_NEAR_REVIEW_RATIO = 0.05
LENGTH_TOLERANCE_MM = 0.000001

REASON_CODE_ORDER = (
    "VALID_GEOMETRY",
    "NO_OPENINGS_FOR_REVIEW",
    "EXTREME_EDGE_PLACEMENT",
    "IMPLAUSIBLE_DIMENSION",
    "PARTIAL_OVERLAP_REVIEW",
    "DUPLICATE_OPENINGS",
    "OVERLAPPING_OPENINGS",
    "OUT_OF_BOUNDS_OPENING",
    "INCOMPLETE_REQUIRED_GEOMETRY",
    "UNRESOLVED_WALL_REFERENCE",
    "UNRESOLVED_LEVEL_REFERENCE",
    "INTERNAL_INCONSISTENCY",
)
_REASON_ORDER = {code: index for index, code in enumerate(REASON_CODE_ORDER)}


def _reason_sort(codes: set[str] | list[str]) -> list[str]:
    return sorted(set(codes), key=lambda code: (_REASON_ORDER.get(code, 999), code))


def _invalid_reason(message: str) -> str:
    lowered = message.lower()
    if "extends beyond" in lowered or "extends above" in lowered:
        return "OUT_OF_BOUNDS_OPENING"
    if ".wall" in lowered:
        return "UNRESOLVED_WALL_REFERENCE"
    if ".level" in lowered:
        return "UNRESOLVED_LEVEL_REFERENCE"
    if any(
        token in lowered
        for token in (
            "must be an object",
            "must be a number",
            "must contain",
            "must be an array",
            "width_mm",
            "height_mm",
            "offset_mm",
        )
    ):
        return "INCOMPLETE_REQUIRED_GEOMETRY"
    return "INTERNAL_INCONSISTENCY"


def _level_index(reference: Any, levels: list[Any]) -> int | None:
    if isinstance(reference, bool):
        return None
    if isinstance(reference, int):
        return reference if 0 <= reference < len(levels) else None
    if isinstance(reference, str):
        for index, level in enumerate(levels):
            if isinstance(level, dict) and level.get("name") == reference:
                return index
    return None


def _parsed_openings(candidate: dict[str, Any]) -> tuple[list[dict[str, Any]], float, float]:
    building = candidate["building"]
    levels = building["levels"]
    footprint = building["footprint"]
    width = float(footprint["width"])
    depth = float(footprint["depth"])
    parsed = []
    for index, opening in enumerate(building.get("openings", [])):
        opening_type = opening["type"]
        sill = float(
            opening.get(
                "sill_height_mm",
                DEFAULT_WINDOW_SILL_HEIGHT_MM if opening_type == "window" else 0,
            )
        )
        parsed.append(
            {
                "source_index": index,
                "type": opening_type,
                "level_index": _level_index(opening["level"], levels),
                "wall": opening["wall"],
                "offset_mm": float(opening["offset_mm"]),
                "width_mm": float(opening["width_mm"]),
                "height_mm": float(opening["height_mm"]),
                "sill_height_mm": sill,
                "wall_span_mm": (
                    width if opening["wall"] in ("north", "south") else depth
                ),
            }
        )
    return parsed, width, depth


def _intersection(left: dict[str, Any], right: dict[str, Any]) -> tuple[float, float]:
    if (
        left["level_index"] != right["level_index"]
        or left["wall"] != right["wall"]
    ):
        return 0.0, 0.0
    horizontal = min(
        left["offset_mm"] + left["width_mm"],
        right["offset_mm"] + right["width_mm"],
    ) - max(left["offset_mm"], right["offset_mm"])
    vertical = min(
        left["sill_height_mm"] + left["height_mm"],
        right["sill_height_mm"] + right["height_mm"],
    ) - max(left["sill_height_mm"], right["sill_height_mm"])
    if horizontal <= LENGTH_TOLERANCE_MM or vertical <= LENGTH_TOLERANCE_MM:
        return 0.0, 0.0
    area = horizontal * vertical
    smaller = min(
        left["width_mm"] * left["height_mm"],
        right["width_mm"] * right["height_mm"],
    )
    return area, area / smaller


def _same_opening(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        left["level_index"] == right["level_index"]
        and left["wall"] == right["wall"]
        and left["type"] == right["type"]
        and all(
            abs(left[key] - right[key]) <= LENGTH_TOLERANCE_MM
            for key in ("offset_mm", "width_mm", "height_mm", "sill_height_mm")
        )
    )


def _dimension_plausible(opening: dict[str, Any]) -> bool:
    width = opening["width_mm"]
    height = opening["height_mm"]
    if opening["type"] == "door":
        return 600 <= width <= 1800 and 1800 <= height <= 3000
    return 300 <= width <= 5000 and 300 <= height <= 3000


def assess_candidate(candidate: Any) -> dict[str, Any]:
    """Return a deterministic, Score-independent label assessment."""
    try:
        validated = validate_archseed(candidate)
    except (ValidationError, TypeError, KeyError) as exc:
        reason = _invalid_reason(str(exc))
        return {
            "label": "REJECT",
            "reason_codes": [reason],
            "validator_status": "INVALID",
            "validator_message": str(exc),
            "diagnostics": {
                "opening_count": None,
                "duplicate_pair_count": None,
                "complete_or_containment_overlap_pair_count": None,
                "partial_overlap_pair_count": None,
                "touching_pair_count": None,
                "edge_near_opening_count": None,
                "implausible_dimension_count": None,
            },
        }

    parsed, _width, _depth = _parsed_openings(validated)
    reasons: set[str] = {"VALID_GEOMETRY"}
    duplicate = complete_overlap = partial_overlap = touching = 0
    for left, right in combinations(parsed, 2):
        if left["level_index"] != right["level_index"] or left["wall"] != right["wall"]:
            continue
        if _same_opening(left, right):
            duplicate += 1
            continue
        area, ratio = _intersection(left, right)
        if area > 0 and ratio >= 1.0 - LENGTH_TOLERANCE_MM:
            complete_overlap += 1
        elif area > 0:
            partial_overlap += 1
        else:
            left_end = left["offset_mm"] + left["width_mm"]
            right_end = right["offset_mm"] + right["width_mm"]
            if (
                abs(left_end - right["offset_mm"]) <= LENGTH_TOLERANCE_MM
                or abs(right_end - left["offset_mm"]) <= LENGTH_TOLERANCE_MM
            ):
                touching += 1

    if duplicate:
        reasons.add("DUPLICATE_OPENINGS")
    if complete_overlap:
        reasons.add("OVERLAPPING_OPENINGS")
    if partial_overlap:
        reasons.add("PARTIAL_OVERLAP_REVIEW")

    edge_near = sum(
        min(
            opening["offset_mm"] / opening["wall_span_mm"],
            (
                opening["wall_span_mm"]
                - opening["offset_mm"]
                - opening["width_mm"]
            )
            / opening["wall_span_mm"],
        )
        < EDGE_NEAR_REVIEW_RATIO
        for opening in parsed
    )
    if edge_near:
        reasons.add("EXTREME_EDGE_PLACEMENT")

    implausible = sum(not _dimension_plausible(opening) for opening in parsed)
    if implausible:
        reasons.add("IMPLAUSIBLE_DIMENSION")
    if not parsed:
        reasons.add("NO_OPENINGS_FOR_REVIEW")

    if duplicate or complete_overlap:
        label = "REJECT"
    elif partial_overlap or edge_near or implausible or not parsed:
        label = "REVIEW"
    else:
        label = "ACCEPT"
    return {
        "label": label,
        "reason_codes": _reason_sort(reasons),
        "validator_status": "VALID",
        "validator_message": "VALID",
        "diagnostics": {
            "opening_count": len(parsed),
            "duplicate_pair_count": duplicate,
            "complete_or_containment_overlap_pair_count": complete_overlap,
            "partial_overlap_pair_count": partial_overlap,
            "touching_pair_count": touching,
            "edge_near_opening_count": edge_near,
            "implausible_dimension_count": implausible,
        },
    }


def create_ground_truth_record(
    candidate: Any,
    *,
    candidate_reference: str,
    source: str,
    reviewer_type: str,
    created_at: str,
    notes: str = "",
) -> dict[str, Any]:
    if source not in SOURCES:
        raise ValueError(f"Unsupported ground-truth source: {source}")
    if reviewer_type not in REVIEWER_TYPES:
        raise ValueError(f"Unsupported reviewer type: {reviewer_type}")
    assessment = assess_candidate(candidate)
    return {
        "schema_version": QUALITY_GROUND_TRUTH_SCHEMA_VERSION,
        "label": assessment["label"],
        "reason_codes": assessment["reason_codes"],
        "notes": notes,
        "source": source,
        "reviewer_type": reviewer_type,
        "created_at": created_at,
        "candidate_reference": candidate_reference,
        "score_independent": True,
        "validator_status": assessment["validator_status"],
        "validator_message": assessment["validator_message"],
        "diagnostics": assessment["diagnostics"],
    }


def validate_ground_truth_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("Ground truth record must be an object.")
    required = {
        "schema_version",
        "label",
        "reason_codes",
        "notes",
        "source",
        "reviewer_type",
        "created_at",
        "candidate_reference",
        "score_independent",
    }
    missing = sorted(required - set(record))
    if missing:
        raise ValueError(f"Ground truth record missing fields: {', '.join(missing)}")
    if record["schema_version"] != QUALITY_GROUND_TRUTH_SCHEMA_VERSION:
        raise ValueError("Unsupported ground truth schema version.")
    if record["label"] not in LABELS:
        raise ValueError("Unsupported ground truth label.")
    if record["source"] not in SOURCES or record["reviewer_type"] not in REVIEWER_TYPES:
        raise ValueError("Unsupported label provenance.")
    if record["score_independent"] is not True:
        raise ValueError("Ground truth record must be Score-independent.")
    if not isinstance(record["reason_codes"], list) or record["reason_codes"] != _reason_sort(record["reason_codes"]):
        raise ValueError("Reason codes must be a deterministic ordered list.")
    return record
