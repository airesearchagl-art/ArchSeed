from __future__ import annotations

import argparse
import glob
import json
import math
import re
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ANALYSIS_VERSION = "0.9"

try:
    from tools.generation_condition_analysis import analyze_generation_conditions
    from tools.policy3_score_analysis import analyze_policy3_scores
except ModuleNotFoundError:
    from generation_condition_analysis import analyze_generation_conditions
    from policy3_score_analysis import analyze_policy3_scores
KNOWN_SCORE_STATUSES = ("COMPLETE", "PARTIAL", "NOT_CALCULATED")
RAW_REPAIR_STATUSES = (
    "NOT_NEEDED",
    "SUCCEEDED",
    "FAILED",
    "NOT_APPLICABLE",
    "UNKNOWN",
    "absent",
    "null",
    "unsupported",
)
RAW_VALIDATION_STATUSES = (
    "VALID",
    "INVALID",
    "UNKNOWN",
    "absent",
    "null",
    "unsupported",
)
KNOWN_BREAKDOWN_ITEMS = (
    "base",
    "validation",
    "repair",
    "door",
    "window",
    "aspect_ratio",
    "opening_ratio",
    "structural_validity",
    "metrics_completeness",
    "repair_stability",
    "opening_completeness",
    "geometry_plausibility",
    "position",
    "spacing",
    "dimension_dispersion",
)
POLICY3_METRIC_PATHS = {
    "footprint_perimeter_mm": ("footprint", "footprint_perimeter_mm"),
    "perimeter_to_area_ratio_per_mm": (
        "footprint",
        "perimeter_to_area_ratio_per_mm",
    ),
    "normalized_compactness": ("footprint", "normalized_compactness"),
    "footprint_aspect_deviation": (
        "footprint",
        "footprint_aspect_deviation",
    ),
    "opening_geometry_completeness_ratio": (
        "opening_assignment",
        "opening_geometry_completeness_ratio",
    ),
    "wall_assignment_coverage_ratio": (
        "opening_assignment",
        "wall_assignment_coverage_ratio",
    ),
    "level_reference_coverage_ratio": (
        "opening_assignment",
        "level_reference_coverage_ratio",
    ),
}
DIFFERENTIATION_METRIC_PATHS = {
    "normalized_center_position_variance": ("position", "normalized_center_position_variance"),
    "minimum_edge_clearance_ratio": ("position", "minimum_edge_clearance_ratio"),
    "mean_edge_clearance_ratio": ("position", "mean_edge_clearance_ratio"),
    "edge_near_opening_count": ("position", "edge_near_opening_count"),
    "adjacent_gap_mean_mm": ("spacing", "adjacent_gap_mean_mm"),
    "adjacent_gap_variance_mm2": ("spacing", "adjacent_gap_variance_mm2"),
    "normalized_gap_mean": ("spacing", "normalized_gap_mean"),
    "normalized_gap_variance": ("spacing", "normalized_gap_variance"),
    "negative_gap_count": ("spacing", "negative_gap_count"),
    "width_coefficient_of_variation": ("dimensions", "width_coefficient_of_variation"),
    "height_coefficient_of_variation": ("dimensions", "height_coefficient_of_variation"),
    "area_coefficient_of_variation": ("dimensions", "area_coefficient_of_variation"),
    "sill_ratio_variance": ("vertical_placement", "sill_ratio_variance"),
    "vertical_center_ratio_variance": ("vertical_placement", "vertical_center_ratio_variance"),
    "top_overflow_count": ("vertical_placement", "top_overflow_count"),
    "coverage_variance": ("wall_coverage", "coverage_variance"),
    "coverage_gini": ("wall_coverage", "coverage_gini"),
    "covered_wall_ratio": ("wall_coverage", "covered_wall_ratio"),
    "overlap_area_to_total_opening_area_ratio": ("collision_normalization", "overlap_area_to_total_opening_area_ratio"),
    "overlap_pair_ratio": ("collision_normalization", "overlap_pair_ratio"),
    "duplicate_pair_ratio": ("collision_normalization", "duplicate_pair_ratio"),
    "affected_opening_ratio": ("collision_normalization", "affected_opening_ratio"),
}
NEAR_ZERO_VARIANCE_THRESHOLD = 1e-12
LOCAL_PATH_PATTERN = re.compile(r"(?<!\w)(?:[A-Za-z]:[\\/]|/)[^\s\"']+")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _score_key(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return repr(value)


def _safe_text(value: Any) -> str:
    return LOCAL_PATH_PATTERN.sub("<local-path>", str(value))


def _safe_source_name(path: Path, cwd: Path) -> str:
    resolved = path.expanduser().resolve()
    try:
        return resolved.relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return resolved.name


def expand_input_paths(patterns: Iterable[str]) -> list[Path]:
    paths: list[Path] = []
    for pattern in patterns:
        matches = [
            Path(match) for match in sorted(glob.glob(pattern, recursive=True))
        ]
        paths.extend(matches or [Path(pattern)])
    return paths


def normalize_repair_status(candidate: dict[str, Any]) -> str:
    repair_status = candidate.get("repair_status")
    if repair_status == "SUCCEEDED":
        return "AFTER_REPAIR"
    if repair_status == "NOT_NEEDED":
        return "NOT_NEEDED"
    if repair_status is not None:
        return "UNKNOWN"

    repaired = candidate.get("repaired")
    if not isinstance(repaired, bool):
        metrics = candidate.get("quality_metrics")
        if isinstance(metrics, dict):
            repaired = metrics.get("repaired")
    if repaired is True:
        return "AFTER_REPAIR"
    if repaired is False:
        return "WITHOUT_REPAIR"
    return "UNKNOWN"


def _raw_status(
    candidate: Any,
    key: str,
    known_values: tuple[str, ...],
) -> str:
    if not isinstance(candidate, dict):
        return "unsupported"
    if key not in candidate:
        return "absent"
    value = candidate[key]
    if value is None:
        return "null"
    if isinstance(value, str) and value in known_values:
        return value
    return "unsupported"


def raw_repair_status(candidate: Any) -> str:
    return _raw_status(
        candidate,
        "repair_status",
        RAW_REPAIR_STATUSES[:5],
    )


def raw_validation_status(candidate: Any) -> str:
    return _raw_status(
        candidate,
        "final_validation_status",
        RAW_VALIDATION_STATUSES[:3],
    )


def normalize_score_version(candidate: dict[str, Any]) -> str:
    version = candidate.get("quality_score_version")
    if isinstance(version, str) and version.strip():
        return version.strip()
    return "unversioned"


def score_comparison_group(version: str) -> str:
    if version == "unversioned":
        return version
    return version.split(".", 1)[0]


def normalize_candidate_record(
    candidate: Any,
    *,
    source_file: str,
    selected_candidate_path: str | None,
) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        return {
            "source_file": source_file,
            "candidate_index": None,
            "validation_message": "",
            "repair_attempts": 0,
            "generation_outcome": "unknown",
            "generation_error_category": "MalformedCandidateRecord",
            "final_validation_status": "UNKNOWN",
            "repair_category": "UNKNOWN",
            "raw_repair_status": "unsupported",
            "raw_validation_status": "unsupported",
            "quality_metrics_status": "UNKNOWN",
            "quality_score": None,
            "quality_score_status": "UNKNOWN",
            "quality_score_version": "unversioned",
            "selected": False,
            "quality_score_breakdown": {},
            "quality_score_warnings": [],
            "score_status": None,
            "score_total": None,
            "score_max": None,
            "score_components": {},
            "score_gate": {},
            "score_warnings": [],
            "source_metric_schema_versions": {},
            "scoring_policy_id": None,
            "scoring_policy_version": None,
            "breakdown_schema_version": None,
            "score_policy_status": None,
            "selection_eligible": None,
            "ranking_eligible": None,
            "quality_correctness_validated": None,
            "opening_quality_metrics": {},
            "candidate_quality_metrics": {},
            "candidate_quality_metrics_availability": "malformed",
            "candidate_differentiation_metrics": {},
            "candidate_differentiation_metrics_availability": "malformed",
            "candidate_fingerprints": {},
            "candidate_fingerprints_availability": "malformed",
            "quality_metrics": {},
            "identity": None,
            "malformed": True,
        }

    malformed = False
    score_value = candidate.get("quality_score", candidate.get("score_total"))
    score = _finite_number(score_value)
    if score_value is not None and score is None:
        malformed = True

    breakdown = candidate.get("quality_score_breakdown", {})
    if not isinstance(breakdown, dict):
        breakdown = {}
        malformed = True

    raw_warnings = candidate.get("quality_score_warnings", [])
    if not isinstance(raw_warnings, list):
        raw_warnings = []
        malformed = True
    warnings = [_safe_text(item) for item in raw_warnings if isinstance(item, str)]
    if len(warnings) != len(raw_warnings):
        malformed = True

    score_total = _finite_number(candidate.get("score_total", score_value))
    score_max = _finite_number(candidate.get("score_max"))
    score_components = candidate.get("score_components", breakdown)
    if not isinstance(score_components, dict):
        score_components = {}
        malformed = True
    score_gate = candidate.get("score_gate", {})
    if not isinstance(score_gate, dict):
        score_gate = {}
        malformed = True
    raw_score_warnings = candidate.get("score_warnings", raw_warnings)
    if not isinstance(raw_score_warnings, list):
        raw_score_warnings = []
        malformed = True
    score_warnings = [
        _safe_text(item) for item in raw_score_warnings if isinstance(item, str)
    ]
    source_metric_schema_versions = candidate.get(
        "source_metric_schema_versions", {}
    )
    if not isinstance(source_metric_schema_versions, dict):
        source_metric_schema_versions = {}
        malformed = True

    json_path = candidate.get("json_path")
    candidate_index = candidate.get("candidate_index")
    identity = None
    if isinstance(json_path, str) and candidate_index is not None:
        identity = (json_path.replace("\\", "/"), str(candidate_index))

    selected = candidate.get("selected")
    if not isinstance(selected, bool):
        selected = bool(
            selected_candidate_path
            and isinstance(json_path, str)
            and json_path.replace("\\", "/")
            == selected_candidate_path.replace("\\", "/")
        )

    final_status = candidate.get("final_validation_status")
    if not isinstance(final_status, str):
        final_status = "UNKNOWN"

    metrics_status = candidate.get("quality_metrics_status")
    if not isinstance(metrics_status, str):
        metrics_status = "UNKNOWN"

    score_status = candidate.get("quality_score_status")
    if not isinstance(score_status, str):
        score_status = "UNKNOWN"
    policy3_score_status = candidate.get("score_status")
    if not isinstance(policy3_score_status, str):
        policy3_score_status = None

    opening_quality = candidate.get("opening_quality_metrics", {})
    if not isinstance(opening_quality, dict):
        opening_quality = {}
        malformed = True
    if "candidate_quality_metrics" not in candidate:
        candidate_quality_metrics = {}
        candidate_quality_metrics_availability = "absent"
    elif candidate["candidate_quality_metrics"] is None:
        candidate_quality_metrics = {}
        candidate_quality_metrics_availability = "null"
    elif isinstance(candidate["candidate_quality_metrics"], dict):
        candidate_quality_metrics = candidate["candidate_quality_metrics"]
        candidate_quality_metrics_availability = "available"
    else:
        candidate_quality_metrics = {}
        candidate_quality_metrics_availability = "malformed"
        malformed = True
    if "candidate_differentiation_metrics" not in candidate:
        differentiation_metrics = {}
        differentiation_metrics_availability = "absent"
    elif candidate["candidate_differentiation_metrics"] is None:
        differentiation_metrics = {}
        differentiation_metrics_availability = "null"
    elif isinstance(candidate["candidate_differentiation_metrics"], dict):
        differentiation_metrics = candidate["candidate_differentiation_metrics"]
        differentiation_metrics_availability = "available"
    else:
        differentiation_metrics = {}
        differentiation_metrics_availability = "malformed"
        malformed = True
    quality_metrics = candidate.get("quality_metrics", {})
    if not isinstance(quality_metrics, dict):
        quality_metrics = {}
        malformed = True
    if "candidate_fingerprints" not in candidate:
        candidate_fingerprints = {}
        candidate_fingerprints_availability = "absent"
    elif isinstance(candidate.get("candidate_fingerprints"), dict):
        candidate_fingerprints = candidate["candidate_fingerprints"]
        candidate_fingerprints_availability = "available"
    else:
        candidate_fingerprints = {}
        candidate_fingerprints_availability = "malformed"
        malformed = True

    return {
        "source_file": source_file,
        "candidate_index": candidate_index,
        "validation_message": (
            candidate.get("validation_message")
            if isinstance(candidate.get("validation_message"), str)
            else ""
        ),
        "repair_attempts": (
            candidate.get("repair_attempts")
            if isinstance(candidate.get("repair_attempts"), int)
            and not isinstance(candidate.get("repair_attempts"), bool)
            else 0
        ),
        "generation_outcome": (
            candidate.get("generation_outcome")
            if candidate.get("generation_outcome") in {"completed", "failed"}
            else "unknown"
        ),
        "generation_error_category": (
            candidate.get("generation_error_category")
            if isinstance(candidate.get("generation_error_category"), str)
            else None
        ),
        "final_validation_status": final_status,
        "repair_category": normalize_repair_status(candidate),
        "raw_repair_status": raw_repair_status(candidate),
        "raw_validation_status": raw_validation_status(candidate),
        "quality_metrics_status": metrics_status,
        "quality_score": score,
        "quality_score_status": score_status,
        "quality_score_version": normalize_score_version(candidate),
        "selected": selected,
        "quality_score_breakdown": breakdown,
        "quality_score_warnings": warnings,
        "score_status": policy3_score_status,
        "score_total": score_total,
        "score_max": score_max,
        "score_components": score_components,
        "score_gate": score_gate,
        "score_warnings": score_warnings,
        "source_metric_schema_versions": source_metric_schema_versions,
        "scoring_policy_id": (
            candidate.get("scoring_policy_id")
            if isinstance(candidate.get("scoring_policy_id"), str)
            else None
        ),
        "scoring_policy_version": (
            candidate.get("scoring_policy_version")
            if isinstance(candidate.get("scoring_policy_version"), str)
            else None
        ),
        "breakdown_schema_version": candidate.get("breakdown_schema_version"),
        "score_policy_status": (
            candidate.get("score_policy_status")
            if isinstance(candidate.get("score_policy_status"), str)
            else None
        ),
        "selection_eligible": candidate.get("selection_eligible"),
        "ranking_eligible": candidate.get("ranking_eligible"),
        "quality_correctness_validated": candidate.get(
            "quality_correctness_validated"
        ),
        "opening_quality_metrics": opening_quality,
        "candidate_quality_metrics": candidate_quality_metrics,
        "candidate_quality_metrics_availability": (
            candidate_quality_metrics_availability
        ),
        "candidate_differentiation_metrics": differentiation_metrics,
        "candidate_differentiation_metrics_availability": (
            differentiation_metrics_availability
        ),
        "candidate_fingerprints": candidate_fingerprints,
        "candidate_fingerprints_availability": candidate_fingerprints_availability,
        "quality_metrics": quality_metrics,
        "identity": identity,
        "malformed": malformed,
    }


def load_candidate_records(
    paths: Iterable[Path],
    *,
    cwd: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    base = cwd or Path.cwd()
    documents: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for path in paths:
        source_file = _safe_source_name(path, base)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(
                payload.get("candidates"), list
            ):
                raise ValueError("JSON does not contain a candidate array")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures.append(
                {
                    "source_file": source_file,
                    "error": f"{type(exc).__name__}: {_safe_text(exc)}",
                }
            )
            continue

        selected_path = payload.get("selected_candidate")
        if not isinstance(selected_path, str):
            selected_path = None
        session_analyzable = any(
            key in payload for key in ("generator_mode", "user_prompt", "created_at")
        ) or all(
            key in payload for key in ("prompt_id", "model_id", "candidate_count")
        )
        records = [
            normalize_candidate_record(
                candidate,
                source_file=source_file,
                selected_candidate_path=selected_path,
            )
            for candidate in payload["candidates"]
        ]
        documents.append(
            {
                "source_file": source_file,
                "session_analyzable": session_analyzable,
                "model_id": (
                    payload.get("model_id")
                    if isinstance(payload.get("model_id"), str)
                    else "unreported"
                ),
                "prompt_id": (
                    payload.get("prompt_id")
                    if isinstance(payload.get("prompt_id"), str)
                    else "unreported"
                ),
                "generation_metadata": (
                    payload.get("generation_metadata")
                    if isinstance(payload.get("generation_metadata"), dict)
                    else {}
                ),
                "records": records,
            }
        )
    return documents, failures


def _fingerprint_session_analysis(records: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("raw_fingerprint", "structural_fingerprint", "coarse_fingerprint")
    values = {
        key: [
            record["candidate_fingerprints"].get(key)
            for record in records
            if isinstance(record.get("candidate_fingerprints"), dict)
            and isinstance(record["candidate_fingerprints"].get(key), str)
        ]
        for key in keys
    }
    pair_count = len(records) * (len(records) - 1) // 2
    fingerprinted_count = len(values["raw_fingerprint"])
    fingerprint_comparable_pair_count = (
        fingerprinted_count * (fingerprinted_count - 1) // 2
    )
    identical_pairs = {key: 0 for key in keys}
    metric_relationship = Counter()
    for left_index, left in enumerate(records):
        for right in records[left_index + 1 :]:
            left_fp = left.get("candidate_fingerprints", {})
            right_fp = right.get("candidate_fingerprints", {})
            for key in keys:
                left_value = left_fp.get(key) if isinstance(left_fp, dict) else None
                right_value = right_fp.get(key) if isinstance(right_fp, dict) else None
                if isinstance(left_value, str) and left_value == right_value:
                    identical_pairs[key] += 1
            left_metrics = left.get("candidate_differentiation_metrics", {})
            right_metrics = right.get("candidate_differentiation_metrics", {})
            left_structural = (
                left_fp.get("structural_fingerprint")
                if isinstance(left_fp, dict)
                else None
            )
            right_structural = (
                right_fp.get("structural_fingerprint")
                if isinstance(right_fp, dict)
                else None
            )
            if not (
                isinstance(left_structural, str)
                and isinstance(right_structural, str)
                and isinstance(left_metrics, dict)
                and left_metrics
                and isinstance(right_metrics, dict)
                and right_metrics
            ):
                continue
            metric_equal = (
                json.dumps(left_metrics, sort_keys=True, separators=(",", ":"))
                == json.dumps(right_metrics, sort_keys=True, separators=(",", ":"))
            )
            structural_equal = left_structural == right_structural
            metric_relationship[
                f"structural_{'same' if structural_equal else 'different'}__metrics_{'same' if metric_equal else 'different'}"
            ] += 1

    def diversity_rate(items: list[str]) -> float | None:
        if not items:
            return None
        if len(items) == 1:
            return 1.0
        return (len(set(items)) - 1) / (len(items) - 1)

    return {
        "candidate_count": len(records),
        "fingerprinted_candidate_count": len(values["raw_fingerprint"]),
        "pair_count": pair_count,
        "fingerprint_comparable_pair_count": fingerprint_comparable_pair_count,
        "unique_raw_fingerprint_count": len(set(values["raw_fingerprint"])),
        "unique_structural_fingerprint_count": len(
            set(values["structural_fingerprint"])
        ),
        "unique_coarse_fingerprint_count": len(set(values["coarse_fingerprint"])),
        "raw_diversity_rate": diversity_rate(values["raw_fingerprint"]),
        "structural_diversity_rate": diversity_rate(
            values["structural_fingerprint"]
        ),
        "coarse_diversity_rate": diversity_rate(values["coarse_fingerprint"]),
        "identical_raw_pair_count": identical_pairs["raw_fingerprint"],
        "identical_structural_pair_count": identical_pairs[
            "structural_fingerprint"
        ],
        "identical_coarse_pair_count": identical_pairs["coarse_fingerprint"],
        "identical_raw_pair_rate_among_comparable": (
            identical_pairs["raw_fingerprint"] / fingerprint_comparable_pair_count
            if fingerprint_comparable_pair_count
            else None
        ),
        "identical_structural_pair_rate_among_comparable": (
            identical_pairs["structural_fingerprint"]
            / fingerprint_comparable_pair_count
            if fingerprint_comparable_pair_count
            else None
        ),
        "fingerprint_metric_relationship": dict(sorted(metric_relationship.items())),
    }


def _generation_configuration_key(metadata: dict[str, Any]) -> str:
    selected = {
        key: metadata.get(key)
        for key in (
            "temperature",
            "top_p",
            "seed_strategy",
            "candidate_variation_strategy",
        )
    }
    return json.dumps(selected, sort_keys=True, separators=(",", ":"))


def analyze_candidate_fingerprint_diversity(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    sessions = []
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {
        "model": {},
        "prompt": {},
        "generation_configuration": {},
    }
    for document in documents:
        if not document.get("session_analyzable"):
            continue
        analysis = _fingerprint_session_analysis(document["records"])
        metadata = document.get("generation_metadata", {})
        configuration_key = _generation_configuration_key(metadata)
        sessions.append(
            {
                "source_file": document["source_file"],
                "model_id": document["model_id"],
                "prompt_id": document["prompt_id"],
                "generation_configuration": metadata,
                "analysis": analysis,
            }
        )
        for group_name, key in (
            ("model", document["model_id"]),
            ("prompt", document["prompt_id"]),
            ("generation_configuration", configuration_key),
        ):
            grouped[group_name].setdefault(key, []).extend(document["records"])

    return {
        "fingerprint_schema_versions": dict(
            sorted(
                Counter(
                    record.get("candidate_fingerprints", {}).get(
                        "candidate_fingerprint_schema_version", "unavailable"
                    )
                    for document in documents
                    for record in document["records"]
                ).items()
            )
        ),
        "sessions": sessions,
        "by_model": {
            key: _fingerprint_session_analysis(records)
            for key, records in sorted(grouped["model"].items())
        },
        "by_prompt": {
            key: _fingerprint_session_analysis(records)
            for key, records in sorted(grouped["prompt"].items())
        },
        "by_generation_configuration": {
            key: _fingerprint_session_analysis(records)
            for key, records in sorted(
                grouped["generation_configuration"].items()
            )
        },
    }


def analyze_score_distribution(records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [
        record["quality_score"]
        for record in records
        if record["quality_score"] is not None
    ]
    frequency = Counter(scores)
    if not scores:
        return {
            "count": 0,
            "minimum": None,
            "maximum": None,
            "mean": None,
            "median": None,
            "standard_deviation": None,
            "unique_score_count": 0,
            "mode_scores": [],
            "mode_count": 0,
            "score_frequency": {},
        }

    mode_count = max(frequency.values())
    mode_scores = sorted(score for score, count in frequency.items() if count == mode_count)
    return {
        "count": len(scores),
        "minimum": min(scores),
        "maximum": max(scores),
        "mean": statistics.fmean(scores),
        "median": statistics.median(scores),
        "standard_deviation": statistics.pstdev(scores),
        "unique_score_count": len(frequency),
        "mode_scores": mode_scores,
        "mode_count": mode_count,
        "score_frequency": {
            _score_key(score): frequency[score] for score in sorted(frequency)
        },
    }


def analyze_concentration(score_distribution: dict[str, Any]) -> dict[str, Any]:
    count = int(score_distribution["count"])
    frequency = score_distribution["score_frequency"]
    if count == 0:
        return {
            "score_100_count": 0,
            "score_100_rate": None,
            "top_score_count": 0,
            "top_score_rate": None,
            "most_common_score": None,
            "most_common_score_count": 0,
            "most_common_score_rate": None,
        }

    maximum = float(score_distribution["maximum"])
    top_count = int(frequency[_score_key(maximum)])
    mode_scores = score_distribution["mode_scores"]
    most_common = float(min(mode_scores))
    most_common_count = int(score_distribution["mode_count"])
    score_100_count = int(frequency.get("100", 0))
    return {
        "score_100_count": score_100_count,
        "score_100_rate": score_100_count / count,
        "top_score_count": top_count,
        "top_score_rate": top_count / count,
        "most_common_score": most_common,
        "most_common_score_count": most_common_count,
        "most_common_score_rate": most_common_count / count,
    }


def analyze_session_ties(documents: list[dict[str, Any]]) -> dict[str, Any]:
    sessions = [doc for doc in documents if doc["session_analyzable"]]
    files_without_boundary = len(documents) - len(sessions)
    multiple = ties = all_equal = mixed_versions = 0
    unique_counts: list[int] = []
    for document in sessions:
        scored_records = [
            record
            for record in document["records"]
            if record["quality_score"] is not None
        ]
        if len(
            {
                score_comparison_group(record["quality_score_version"])
                for record in scored_records
            }
        ) > 1:
            mixed_versions += 1
            continue
        scores = [
            record["quality_score"]
            for record in scored_records
        ]
        if scores:
            unique_counts.append(len(set(scores)))
        if len(scores) < 2:
            continue
        multiple += 1
        if scores.count(max(scores)) > 1:
            ties += 1
        if len(set(scores)) == 1:
            all_equal += 1
    return {
        "sessions_analyzed": len(sessions),
        "files_without_session_boundary": files_without_boundary,
        "sessions_excluded_for_mixed_score_versions": mixed_versions,
        "sessions_with_multiple_scored_candidates": multiple,
        "sessions_with_top_score_tie": ties,
        "top_score_tie_rate": ties / multiple if multiple else None,
        "average_unique_scores_per_session": (
            statistics.fmean(unique_counts) if unique_counts else None
        ),
        "sessions_where_all_scored_candidates_equal": all_equal,
        "all_candidates_equal_session_rate": (
            all_equal / multiple if multiple else None
        ),
    }


def analyze_selection_relationship(
    documents: list[dict[str, Any]], records: list[dict[str, Any]]
) -> dict[str, Any]:
    selected_records = [record for record in records if record["selected"]]
    selected_scores = [
        record["quality_score"]
        for record in selected_records
        if record["quality_score"] is not None
    ]
    selected_frequency = Counter(selected_scores)
    highest = not_highest = tied = unavailable = 0
    for document in documents:
        if not document["session_analyzable"]:
            continue
        scored_records = [
            record
            for record in document["records"]
            if record["quality_score"] is not None
        ]
        if len(
            {
                score_comparison_group(record["quality_score_version"])
                for record in scored_records
            }
        ) > 1:
            unavailable += 1
            continue
        scores = [
            record["quality_score"]
            for record in scored_records
        ]
        selected = [record for record in document["records"] if record["selected"]]
        if len(selected) != 1 or selected[0]["quality_score"] is None or not scores:
            unavailable += 1
            continue
        selected_score = selected[0]["quality_score"]
        top_score = max(scores)
        if selected_score < top_score:
            not_highest += 1
        elif scores.count(top_score) > 1:
            tied += 1
        else:
            highest += 1
    comparable = highest + not_highest + tied
    agreement = highest + tied
    return {
        "selected_candidate_count": len(selected_records),
        "selected_with_score_count": len(selected_scores),
        "selected_score_mean": (
            statistics.fmean(selected_scores) if selected_scores else None
        ),
        "selected_score_distribution": {
            _score_key(score): selected_frequency[score]
            for score in sorted(selected_frequency)
        },
        "sessions_where_selected_had_highest_score": highest,
        "sessions_where_selected_did_not_have_highest_score": not_highest,
        "sessions_where_selected_tied_for_highest_score": tied,
        "sessions_where_comparison_not_possible": unavailable,
        "sessions_with_selected_highest_comparison": comparable,
        "sessions_where_selected_matched_highest_score": agreement,
        "selected_highest_agreement_rate": (
            agreement / comparable if comparable else None
        ),
    }


def analyze_breakdowns(
    records: list[dict[str, Any]], total_candidate_records: int
) -> tuple[dict[str, Any], set[int]]:
    item_points: dict[str, list[float]] = {
        item: [] for item in KNOWN_BREAKDOWN_ITEMS
    }
    appearances: Counter[str] = Counter()
    malformed_record_indexes: set[int] = set()
    for record_index, record in enumerate(records):
        breakdown = record["quality_score_breakdown"]
        for name, component in breakdown.items():
            appearances[str(name)] += 1
            item_points.setdefault(str(name), [])
            if not isinstance(component, dict):
                malformed_record_indexes.add(record_index)
                continue
            points = _finite_number(component.get("points"))
            if points is None:
                malformed_record_indexes.add(record_index)
                continue
            item_points[str(name)].append(points)

    analysis = {}
    for name in sorted(item_points):
        points = item_points[name]
        frequency = Counter(points)
        analysis[name] = {
            "appearance_count": appearances[name],
            "points_frequency": {
                _score_key(value): frequency[value] for value in sorted(frequency)
            },
            "average_points": statistics.fmean(points) if points else None,
            "minimum_points": min(points) if points else None,
            "maximum_points": max(points) if points else None,
            "points_variance": statistics.pvariance(points) if points else None,
            "points_standard_deviation": (
                statistics.pstdev(points) if points else None
            ),
            "missing_count": total_candidate_records - appearances[name],
        }
    return analysis, malformed_record_indexes


def analyze_warnings(
    records: list[dict[str, Any]], *, malformed_record_count: int
) -> dict[str, Any]:
    warning_frequency: Counter[str] = Counter()
    candidates_with_warnings = 0
    for record in records:
        warnings = record["quality_score_warnings"]
        if warnings:
            candidates_with_warnings += 1
            warning_frequency.update(warnings)
    return {
        "candidates_with_warnings": candidates_with_warnings,
        "warning_frequency": dict(sorted(warning_frequency.items())),
        "malformed_record_count": malformed_record_count,
    }


def _linear_percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    if lower_index == upper_index:
        return ordered[lower_index]
    lower = ordered[lower_index]
    upper = ordered[upper_index]
    return lower + (upper - lower) * (position - lower_index)


def analyze_opening_quality(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    metric_paths = {
        "maximum_wall_concentration_ratio": (
            "distribution",
            "maximum_wall_concentration_ratio",
        ),
        "normalized_shannon_entropy": (
            "distribution",
            "normalized_shannon_entropy",
        ),
        "gini_coefficient": ("distribution", "gini_coefficient"),
        "exact_duplicate_pair_count": (
            "collision",
            "exact_duplicate_pair_count",
        ),
        "overlapping_pair_count": (
            "collision",
            "overlapping_pair_count",
        ),
        "total_overlap_area": ("collision", "total_overlap_area"),
        "maximum_overlap_ratio": ("collision", "maximum_overlap_ratio"),
    }
    status_counts: Counter[str] = Counter()
    schema_versions: Counter[str] = Counter()
    warning_codes: Counter[str] = Counter()
    missing_fields: Counter[str] = Counter()
    distribution_statuses: Counter[str] = Counter()
    collision_statuses: Counter[str] = Counter()
    metric_values = {name: [] for name in metric_paths}
    absent_counts: Counter[str] = Counter()
    null_counts: Counter[str] = Counter()
    collision_totals = {
        "exact_duplicate_pair_count": 0,
        "overlapping_pair_count": 0,
        "total_overlap_area": 0.0,
    }
    candidates_with_duplicates = 0
    candidates_with_overlaps = 0
    candidates_with_any_collision = 0
    collision_calculable_candidate_count = 0
    candidates_with_warnings = 0
    analyzed_candidates = 0
    malformed_records = 0

    for record in records:
        metrics = record["opening_quality_metrics"]
        if not metrics:
            status_counts["UNAVAILABLE"] += 1
            for name in metric_paths:
                absent_counts[name] += 1
            continue
        analyzed_candidates += 1
        status = metrics.get("calculation_status")
        status_counts[status if isinstance(status, str) else "UNKNOWN"] += 1
        version = metrics.get("opening_quality_metrics_schema_version")
        schema_versions[
            version if isinstance(version, str) and version else "unversioned"
        ] += 1
        distribution = metrics.get("distribution")
        collision_group = metrics.get("collision")
        distribution_status = (
            distribution.get("calculation_status")
            if isinstance(distribution, dict)
            else None
        )
        collision_status = (
            collision_group.get("calculation_status")
            if isinstance(collision_group, dict)
            else None
        )
        distribution_statuses[
            distribution_status
            if isinstance(distribution_status, str)
            else "UNKNOWN"
        ] += 1
        collision_statuses[
            collision_status
            if isinstance(collision_status, str)
            else "UNKNOWN"
        ] += 1

        raw_warnings = metrics.get("warnings", [])
        if not isinstance(raw_warnings, list):
            raw_warnings = []
            malformed_records += 1
        if raw_warnings:
            candidates_with_warnings += 1
        for warning in raw_warnings:
            if isinstance(warning, dict) and isinstance(warning.get("code"), str):
                warning_codes[warning["code"]] += 1
            else:
                malformed_records += 1
        for field in metrics.get("missing_fields", []):
            if isinstance(field, str):
                missing_fields[field] += 1

        for name, (group_name, field_name) in metric_paths.items():
            group = metrics.get(group_name)
            if not isinstance(group, dict) or field_name not in group:
                absent_counts[name] += 1
                continue
            raw_value = group[field_name]
            if raw_value is None:
                null_counts[name] += 1
                continue
            value = _finite_number(raw_value)
            if value is None:
                malformed_records += 1
                continue
            metric_values[name].append(value)

        collision = metrics.get("collision", {})
        if not isinstance(collision, dict):
            continue
        duplicate_count = _finite_number(
            collision.get("exact_duplicate_pair_count")
        )
        overlap_count = _finite_number(collision.get("overlapping_pair_count"))
        overlap_area = _finite_number(collision.get("total_overlap_area"))
        collision_calculable_candidate_count += int(
            duplicate_count is not None or overlap_count is not None
        )
        if duplicate_count is not None:
            collision_totals["exact_duplicate_pair_count"] += int(
                duplicate_count
            )
            candidates_with_duplicates += int(duplicate_count > 0)
        if overlap_count is not None:
            collision_totals["overlapping_pair_count"] += int(overlap_count)
            candidates_with_overlaps += int(overlap_count > 0)
        if overlap_area is not None:
            collision_totals["total_overlap_area"] += overlap_area
        candidates_with_any_collision += int(
            (duplicate_count is not None and duplicate_count > 0)
            or (overlap_count is not None and overlap_count > 0)
        )

    metric_statistics = {}
    for name, values in metric_values.items():
        frequency = Counter(values)
        metric_statistics[name] = {
            "count": len(values),
            "minimum": min(values) if values else None,
            "maximum": max(values) if values else None,
            "mean": statistics.fmean(values) if values else None,
            "median": statistics.median(values) if values else None,
            "population_variance": (
                statistics.pvariance(values) if values else None
            ),
            "population_standard_deviation": (
                statistics.pstdev(values) if values else None
            ),
            "unique_value_count": len(frequency),
            "zero_count": sum(value == 0 for value in values),
            "nonzero_count": sum(value != 0 for value in values),
            "p25": _linear_percentile(values, 0.25),
            "p75": _linear_percentile(values, 0.75),
            "p90": _linear_percentile(values, 0.90),
            "absent_count": absent_counts[name],
            "null_count": null_counts[name],
        }

    total_candidate_records = len(records)
    status_distribution = dict(sorted(status_counts.items()))
    available_status_distribution = {
        status: count
        for status, count in status_distribution.items()
        if status != "UNAVAILABLE"
    }
    return {
        "total_candidate_records": total_candidate_records,
        "candidates_with_opening_quality_metrics": analyzed_candidates,
        "calculation_status_distribution": status_distribution,
        "calculation_status_rates": (
            {
                status: count / total_candidate_records
                for status, count in status_distribution.items()
            }
            if total_candidate_records
            else None
        ),
        "calculation_status_rates_among_available": (
            {
                status: count / analyzed_candidates
                for status, count in available_status_distribution.items()
            }
            if analyzed_candidates
            else None
        ),
        "distribution_status_distribution": dict(
            sorted(distribution_statuses.items())
        ),
        "collision_status_distribution": dict(
            sorted(collision_statuses.items())
        ),
        "schema_version_distribution": dict(sorted(schema_versions.items())),
        "distribution_statistics": {
            name: metric_statistics[name]
            for name in (
                "maximum_wall_concentration_ratio",
                "normalized_shannon_entropy",
                "gini_coefficient",
            )
        },
        "metric_statistics": metric_statistics,
        "collision_totals": collision_totals,
        "candidates_with_exact_duplicates": candidates_with_duplicates,
        "candidates_with_overlaps": candidates_with_overlaps,
        "candidates_with_any_collision": candidates_with_any_collision,
        "collision_calculable_candidate_count": (
            collision_calculable_candidate_count
        ),
        "collision_calculable_candidate_rate": (
            collision_calculable_candidate_count / analyzed_candidates
            if analyzed_candidates
            else None
        ),
        "collision_detection_rate": (
            candidates_with_any_collision / analyzed_candidates
            if analyzed_candidates
            else None
        ),
        "collision_detection_rate_among_calculable": (
            candidates_with_any_collision
            / collision_calculable_candidate_count
            if collision_calculable_candidate_count
            else None
        ),
        "duplicate_detection_rate_among_calculable": (
            candidates_with_duplicates / collision_calculable_candidate_count
            if collision_calculable_candidate_count
            else None
        ),
        "overlap_detection_rate_among_calculable": (
            candidates_with_overlaps / collision_calculable_candidate_count
            if collision_calculable_candidate_count
            else None
        ),
        "collision_severity_statistics": {
            name: metric_statistics[name]
            for name in (
                "overlapping_pair_count",
                "total_overlap_area",
                "maximum_overlap_ratio",
            )
        },
        "collision_severity_candidate_counts": {
            "affected_candidate_count": candidates_with_any_collision,
            "calculable_candidate_count": (
                collision_calculable_candidate_count
            ),
            "zero_collision_candidate_count": max(
                collision_calculable_candidate_count
                - candidates_with_any_collision,
                0,
            ),
        },
        "candidates_with_warnings": candidates_with_warnings,
        "warning_candidate_rate": (
            candidates_with_warnings / analyzed_candidates
            if analyzed_candidates
            else None
        ),
        "warning_code_frequency": dict(sorted(warning_codes.items())),
        "missing_field_frequency": dict(sorted(missing_fields.items())),
        "malformed_opening_metric_record_count": malformed_records,
        "malformed_opening_metric_rate": (
            malformed_records / analyzed_candidates
            if analyzed_candidates
            else None
        ),
    }


def analyze_opening_session_variation(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    distribution_metric_names = (
        "maximum_wall_concentration_ratio",
        "normalized_shannon_entropy",
        "gini_coefficient",
    )
    collision_metric_names = (
        "exact_duplicate_pair_count",
        "overlapping_pair_count",
        "total_overlap_area",
        "maximum_overlap_ratio",
    )
    metric_names = distribution_metric_names + collision_metric_names
    sessions = []
    variation_counts = Counter()
    equal_counts = Counter()
    comparable_counts = Counter()
    sessions_with_any_difference = 0
    sessions_with_collision_difference = 0
    sessions_with_distribution_difference = 0
    all_equal_session_count = 0
    comparable_session_count = 0
    for document in documents:
        if not document["session_analyzable"]:
            continue
        analysis = analyze_opening_quality(document["records"])
        unique_counts = {
            name: analysis["metric_statistics"][name]["unique_value_count"]
            for name in metric_names
        }
        for name, unique_count in unique_counts.items():
            variation_counts[name] += int(unique_count > 1)
            equal_counts[name] += int(unique_count == 1)
            comparable_counts[name] += int(unique_count > 0)
        metric_counts = {
            name: analysis["metric_statistics"][name]["count"]
            for name in metric_names
        }
        comparable = any(count >= 2 for count in metric_counts.values())
        distribution_difference = any(
            unique_counts[name] > 1 for name in distribution_metric_names
        )
        collision_difference = any(
            unique_counts[name] > 1 for name in collision_metric_names
        )
        any_difference = distribution_difference or collision_difference
        comparable_session_count += int(comparable)
        sessions_with_any_difference += int(comparable and any_difference)
        sessions_with_collision_difference += int(
            comparable and collision_difference
        )
        sessions_with_distribution_difference += int(
            comparable and distribution_difference
        )
        all_equal_session_count += int(comparable and not any_difference)
        available_counts = [count for count in unique_counts.values() if count > 0]
        sessions.append(
            {
                "source_file": document["source_file"],
                "model_id": document["model_id"],
                "prompt_id": document["prompt_id"],
                "candidate_count": len(document["records"]),
                "unique_value_counts": unique_counts,
                "metric_value_counts": metric_counts,
                "comparable": comparable,
                "has_any_metric_difference": any_difference,
                "has_collision_difference": collision_difference,
                "has_distribution_difference": distribution_difference,
                "all_available_metrics_equal": (
                    all(count == 1 for count in available_counts)
                    if available_counts
                    else None
                ),
            }
        )
    session_count = len(sessions)
    return {
        "session_count": session_count,
        "sessions": sessions,
        "sessions_with_metric_variation": {
            name: variation_counts[name] for name in metric_names
        },
        "sessions_with_metric_data": {
            name: comparable_counts[name] for name in metric_names
        },
        "comparable_session_count": comparable_session_count,
        "sessions_with_any_metric_difference": sessions_with_any_difference,
        "sessions_with_collision_difference": (
            sessions_with_collision_difference
        ),
        "sessions_with_distribution_difference": (
            sessions_with_distribution_difference
        ),
        "all_equal_session_count": all_equal_session_count,
        "difference_session_rate": (
            sessions_with_any_difference / comparable_session_count
            if comparable_session_count
            else None
        ),
        "all_candidates_equal_session_rate": {
            name: (
                equal_counts[name] / comparable_counts[name]
                if comparable_counts[name]
                else None
            )
            for name in metric_names
        },
    }


def analyze_opening_groups(
    documents: list[dict[str, Any]],
    key: str,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        groups.setdefault(document[key], []).extend(document["records"])
    return {
        name: {
            "candidate_count": len(records),
            "analysis": analyze_opening_quality(records),
        }
        for name, records in sorted(groups.items())
    }


def _metric_statistics(
    values: list[float],
    *,
    absent_count: int,
    null_count: int,
) -> dict[str, Any]:
    frequency = Counter(values)
    variance = statistics.pvariance(values) if values else None
    return {
        "count": len(values),
        "minimum": min(values) if values else None,
        "maximum": max(values) if values else None,
        "mean": statistics.fmean(values) if values else None,
        "median": statistics.median(values) if values else None,
        "population_variance": variance,
        "population_standard_deviation": (
            statistics.pstdev(values) if values else None
        ),
        "unique_value_count": len(frequency),
        "zero_count": sum(value == 0 for value in values),
        "nonzero_count": sum(value != 0 for value in values),
        "absent_count": absent_count,
        "null_count": null_count,
    }


def analyze_candidate_quality_metrics(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    status_counts: Counter[str] = Counter()
    schema_versions = {
        "candidate_quality_metrics_schema_version": Counter(),
        "geometry_quality_metrics_schema_version": Counter(),
        "footprint_quality_metrics_schema_version": Counter(),
    }
    warning_codes: Counter[str] = Counter()
    missing_fields: Counter[str] = Counter()
    metric_values = {name: [] for name in POLICY3_METRIC_PATHS}
    absent_counts: Counter[str] = Counter()
    null_counts: Counter[str] = Counter()
    available_count = 0
    malformed_count = 0
    top_level_availability: Counter[str] = Counter()

    for record in records:
        metrics = record["candidate_quality_metrics"]
        availability = record["candidate_quality_metrics_availability"]
        top_level_availability[availability] += 1
        if not metrics:
            status_counts["UNAVAILABLE"] += 1
            malformed_count += int(availability == "malformed")
            for name in POLICY3_METRIC_PATHS:
                absent_counts[name] += 1
            continue
        available_count += 1
        status = metrics.get("calculation_status")
        status_counts[status if isinstance(status, str) else "UNKNOWN"] += 1
        for field, versions in schema_versions.items():
            raw_version = metrics.get(field)
            versions[
                raw_version
                if isinstance(raw_version, str) and raw_version
                else "unversioned"
            ] += 1

        raw_warnings = metrics.get("warnings", [])
        if not isinstance(raw_warnings, list):
            malformed_count += 1
            raw_warnings = []
        for warning in raw_warnings:
            if isinstance(warning, dict) and isinstance(warning.get("code"), str):
                warning_codes[warning["code"]] += 1
            else:
                malformed_count += 1
        raw_missing = metrics.get("missing_fields", [])
        if not isinstance(raw_missing, list):
            malformed_count += 1
            raw_missing = []
        for field in raw_missing:
            if isinstance(field, str):
                missing_fields[field] += 1
            else:
                malformed_count += 1

        for name, (group_name, field_name) in POLICY3_METRIC_PATHS.items():
            group = metrics.get(group_name)
            if not isinstance(group, dict) or field_name not in group:
                absent_counts[name] += 1
                continue
            raw_value = group[field_name]
            if raw_value is None:
                null_counts[name] += 1
                continue
            value = _finite_number(raw_value)
            if value is None:
                malformed_count += 1
                continue
            metric_values[name].append(value)

    statistics_by_metric = {
        name: _metric_statistics(
            values,
            absent_count=absent_counts[name],
            null_count=null_counts[name],
        )
        for name, values in metric_values.items()
    }
    constant_metrics = [
        name
        for name, item in statistics_by_metric.items()
        if item["count"] > 0 and item["unique_value_count"] == 1
    ]
    zero_variance_metrics = [
        name
        for name, item in statistics_by_metric.items()
        if item["count"] > 0 and item["population_variance"] == 0
    ]
    total = len(records)
    status_distribution = dict(sorted(status_counts.items()))
    available_statuses = {
        status: count
        for status, count in status_distribution.items()
        if status != "UNAVAILABLE"
    }
    return {
        "total_candidate_records": total,
        "candidates_with_candidate_quality_metrics": available_count,
        "top_level_availability_distribution": dict(
            sorted(top_level_availability.items())
        ),
        "calculation_status_distribution": status_distribution,
        "calculation_status_rates": (
            {
                status: count / total
                for status, count in status_distribution.items()
            }
            if total
            else None
        ),
        "calculation_status_rates_among_available": (
            {
                status: count / available_count
                for status, count in available_statuses.items()
            }
            if available_count
            else None
        ),
        "schema_version_distributions": {
            field: dict(sorted(versions.items()))
            for field, versions in schema_versions.items()
        },
        "metric_statistics": statistics_by_metric,
        "constant_metrics": constant_metrics,
        "zero_variance_metrics": zero_variance_metrics,
        "warning_code_frequency": dict(sorted(warning_codes.items())),
        "missing_field_frequency": dict(sorted(missing_fields.items())),
        "malformed_candidate_quality_metric_record_count": malformed_count,
        "malformed_candidate_quality_metric_rate": (
            malformed_count / available_count if available_count else None
        ),
    }


def analyze_candidate_quality_session_variation(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    sessions = []
    comparable_session_count = 0
    sessions_with_any_difference = 0
    all_candidates_equal_session_count = 0
    variation_counts: Counter[str] = Counter()
    constant_counts: Counter[str] = Counter()
    comparable_counts: Counter[str] = Counter()
    for document in documents:
        if not document["session_analyzable"]:
            continue
        analysis = analyze_candidate_quality_metrics(document["records"])
        unique_counts = {
            name: analysis["metric_statistics"][name]["unique_value_count"]
            for name in POLICY3_METRIC_PATHS
        }
        value_counts = {
            name: analysis["metric_statistics"][name]["count"]
            for name in POLICY3_METRIC_PATHS
        }
        comparable = any(count >= 2 for count in value_counts.values())
        has_difference = any(count > 1 for count in unique_counts.values())
        comparable_session_count += int(comparable)
        sessions_with_any_difference += int(comparable and has_difference)
        all_candidates_equal_session_count += int(comparable and not has_difference)
        for name in POLICY3_METRIC_PATHS:
            variation_counts[name] += int(unique_counts[name] > 1)
            constant_counts[name] += int(
                value_counts[name] >= 2 and unique_counts[name] == 1
            )
            comparable_counts[name] += int(value_counts[name] >= 2)
        sessions.append(
            {
                "source_file": document["source_file"],
                "model_id": document["model_id"],
                "prompt_id": document["prompt_id"],
                "candidate_count": len(document["records"]),
                "unique_value_counts": unique_counts,
                "metric_value_counts": value_counts,
                "comparable": comparable,
                "has_any_metric_difference": has_difference,
                "constant_metrics": [
                    name
                    for name in POLICY3_METRIC_PATHS
                    if value_counts[name] >= 2 and unique_counts[name] == 1
                ],
            }
        )
    return {
        "session_count": len(sessions),
        "comparable_session_count": comparable_session_count,
        "sessions_with_any_metric_difference": sessions_with_any_difference,
        "all_candidates_equal_session_count": (
            all_candidates_equal_session_count
        ),
        "difference_session_rate": (
            sessions_with_any_difference / comparable_session_count
            if comparable_session_count
            else None
        ),
        "all_candidates_equal_session_rate": (
            all_candidates_equal_session_count / comparable_session_count
            if comparable_session_count
            else None
        ),
        "sessions_with_metric_variation": {
            name: variation_counts[name] for name in POLICY3_METRIC_PATHS
        },
        "sessions_where_metric_is_constant": {
            name: constant_counts[name] for name in POLICY3_METRIC_PATHS
        },
        "all_candidates_equal_session_rate_by_metric": {
            name: (
                constant_counts[name] / comparable_counts[name]
                if comparable_counts[name]
                else None
            )
            for name in POLICY3_METRIC_PATHS
        },
        "constant_metrics_by_session": {
            session["source_file"]: session["constant_metrics"]
            for session in sessions
        },
        "sessions": sessions,
    }


def analyze_candidate_quality_groups(
    documents: list[dict[str, Any]],
    key: str,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        groups.setdefault(document[key], []).extend(document["records"])
    return {
        name: {
            "candidate_count": len(records),
            "analysis": analyze_candidate_quality_metrics(records),
        }
        for name, records in sorted(groups.items())
    }


def analyze_candidate_quality_schema_versions(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        metrics = record["candidate_quality_metrics"]
        if not metrics:
            version = "unavailable"
        else:
            raw_version = metrics.get("candidate_quality_metrics_schema_version")
            version = (
                raw_version
                if isinstance(raw_version, str) and raw_version
                else "unversioned"
            )
        groups.setdefault(version, []).append(record)
    return {
        version: {
            "candidate_count": len(version_records),
            "analysis": analyze_candidate_quality_metrics(version_records),
        }
        for version, version_records in sorted(groups.items())
    }


def _nested_finite(
    record: dict[str, Any],
    root: str,
    *path: str,
) -> float | None:
    value: Any = record.get(root)
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return _finite_number(value)


def _pearson_correlation(pairs: list[tuple[float, float]]) -> float | None:
    if len(pairs) < 2:
        return None
    x_values = [pair[0] for pair in pairs]
    y_values = [pair[1] for pair in pairs]
    x_mean = statistics.fmean(x_values)
    y_mean = statistics.fmean(y_values)
    x_delta = [value - x_mean for value in x_values]
    y_delta = [value - y_mean for value in y_values]
    denominator = math.sqrt(
        sum(value * value for value in x_delta)
        * sum(value * value for value in y_delta)
    )
    if denominator == 0:
        return None
    return sum(x * y for x, y in zip(x_delta, y_delta)) / denominator


def _differentiation_value(
    record: dict[str, Any],
    metric_name: str,
) -> float | None:
    metrics = record.get("candidate_differentiation_metrics")
    if not isinstance(metrics, dict):
        return None
    components = metrics.get("components")
    if not isinstance(components, dict):
        return None
    component_name, field_name = DIFFERENTIATION_METRIC_PATHS[metric_name]
    component = components.get(component_name)
    if not isinstance(component, dict):
        return None
    return _finite_number(component.get(field_name))


def _differentiation_statistics(
    values: list[float],
    *,
    absent_count: int,
    null_count: int,
) -> dict[str, Any]:
    item = _metric_statistics(
        values,
        absent_count=absent_count,
        null_count=null_count,
    )
    mean = item["mean"]
    item.update(
        {
            "coefficient_of_variation": (
                item["population_standard_deviation"] / mean
                if mean is not None and mean != 0
                else None
            ),
            "p25": _linear_percentile(values, 0.25),
            "p75": _linear_percentile(values, 0.75),
            "p90": _linear_percentile(values, 0.90),
        }
    )
    return item


def analyze_candidate_differentiation_metrics(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    statuses: Counter[str] = Counter()
    component_statuses = {
        name: Counter() for name in (
            "position",
            "spacing",
            "dimensions",
            "vertical_placement",
            "wall_coverage",
            "collision_normalization",
        )
    }
    availability: Counter[str] = Counter()
    versions: Counter[str] = Counter()
    warning_codes: Counter[str] = Counter()
    missing_fields: Counter[str] = Counter()
    values = {name: [] for name in DIFFERENTIATION_METRIC_PATHS}
    absent_counts: Counter[str] = Counter()
    null_counts: Counter[str] = Counter()
    malformed_count = 0
    for record in records:
        state = record.get(
            "candidate_differentiation_metrics_availability", "absent"
        )
        availability[state] += 1
        metrics = record.get("candidate_differentiation_metrics")
        if not isinstance(metrics, dict) or not metrics:
            statuses["UNAVAILABLE"] += 1
            malformed_count += int(state == "malformed")
            for name in DIFFERENTIATION_METRIC_PATHS:
                absent_counts[name] += 1
            continue
        status = metrics.get("calculation_status")
        statuses[status if isinstance(status, str) else "UNKNOWN"] += 1
        version = metrics.get("candidate_differentiation_metrics_schema_version")
        versions[version if isinstance(version, str) and version else "unversioned"] += 1
        components = metrics.get("components")
        if not isinstance(components, dict):
            components = {}
            malformed_count += 1
        for component_name, counts in component_statuses.items():
            component = components.get(component_name)
            component_status = (
                component.get("calculation_status")
                if isinstance(component, dict)
                else "UNAVAILABLE"
            )
            counts[
                component_status
                if isinstance(component_status, str)
                else "UNKNOWN"
            ] += 1
        warnings = metrics.get("warnings", [])
        if not isinstance(warnings, list):
            warnings = []
            malformed_count += 1
        for warning in warnings:
            if isinstance(warning, dict) and isinstance(warning.get("code"), str):
                warning_codes[warning["code"]] += 1
            else:
                malformed_count += 1
        raw_missing = metrics.get("missing_fields", {})
        if not isinstance(raw_missing, dict):
            malformed_count += 1
        else:
            for component_name, paths in raw_missing.items():
                if not isinstance(paths, list):
                    malformed_count += 1
                    continue
                for path in paths:
                    if isinstance(path, str):
                        missing_fields[f"{component_name}:{path}"] += 1
                    else:
                        malformed_count += 1
        for name, (component_name, field_name) in DIFFERENTIATION_METRIC_PATHS.items():
            component = components.get(component_name)
            if not isinstance(component, dict) or field_name not in component:
                absent_counts[name] += 1
                continue
            raw_value = component[field_name]
            if raw_value is None:
                null_counts[name] += 1
                continue
            value = _finite_number(raw_value)
            if value is None:
                malformed_count += 1
                continue
            values[name].append(value)
    metric_statistics = {
        name: _differentiation_statistics(
            metric_values,
            absent_count=absent_counts[name],
            null_count=null_counts[name],
        )
        for name, metric_values in values.items()
    }
    zero_variance = [
        name
        for name, item in metric_statistics.items()
        if item["count"] and item["population_variance"] == 0
    ]
    near_zero_variance = [
        name
        for name, item in metric_statistics.items()
        if item["count"]
        and item["population_variance"] is not None
        and 0 < item["population_variance"] <= NEAR_ZERO_VARIANCE_THRESHOLD
    ]
    return {
        "total_candidate_records": len(records),
        "candidates_with_differentiation_metrics": sum(
            state == "available" for state in (
                record.get("candidate_differentiation_metrics_availability")
                for record in records
            )
        ),
        "top_level_availability_distribution": dict(sorted(availability.items())),
        "calculation_status_distribution": dict(sorted(statuses.items())),
        "component_status_distributions": {
            name: dict(sorted(counts.items()))
            for name, counts in component_statuses.items()
        },
        "schema_version_distribution": dict(sorted(versions.items())),
        "metric_statistics": metric_statistics,
        "zero_variance_metrics": zero_variance,
        "near_zero_variance_metrics": near_zero_variance,
        "near_zero_variance_threshold": NEAR_ZERO_VARIANCE_THRESHOLD,
        "warning_code_frequency": dict(sorted(warning_codes.items())),
        "missing_field_frequency": dict(sorted(missing_fields.items())),
        "malformed_record_count": malformed_count,
    }


def analyze_differentiation_session_variation(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    sessions = []
    comparable = different = equal = 0
    varying: Counter[str] = Counter()
    comparable_by_metric: Counter[str] = Counter()
    for document in documents:
        if not document["session_analyzable"]:
            continue
        analysis = analyze_candidate_differentiation_metrics(document["records"])
        stats = analysis["metric_statistics"]
        unique = {name: item["unique_value_count"] for name, item in stats.items()}
        counts = {name: item["count"] for name, item in stats.items()}
        session_comparable = any(count >= 2 for count in counts.values())
        session_different = any(value > 1 for value in unique.values())
        comparable += int(session_comparable)
        different += int(session_comparable and session_different)
        equal += int(session_comparable and not session_different)
        for name in DIFFERENTIATION_METRIC_PATHS:
            comparable_by_metric[name] += int(counts[name] >= 2)
            varying[name] += int(unique[name] > 1)
        sessions.append(
            {
                "source_file": document["source_file"],
                "model_id": document["model_id"],
                "prompt_id": document["prompt_id"],
                "candidate_count": len(document["records"]),
                "comparable": session_comparable,
                "has_any_metric_difference": session_different,
                "unique_value_counts": unique,
            }
        )
    return {
        "session_count": len(sessions),
        "comparable_session_count": comparable,
        "sessions_with_any_difference": different,
        "all_candidates_equal_session_count": equal,
        "difference_session_rate": different / comparable if comparable else None,
        "all_candidates_equal_session_rate": equal / comparable if comparable else None,
        "sessions_with_metric_variation": {
            name: varying[name] for name in DIFFERENTIATION_METRIC_PATHS
        },
        "difference_session_rate_by_metric": {
            name: (
                varying[name] / comparable_by_metric[name]
                if comparable_by_metric[name]
                else None
            )
            for name in DIFFERENTIATION_METRIC_PATHS
        },
        "sessions": sessions,
    }


def analyze_differentiation_groups(
    documents: list[dict[str, Any]],
    key: str,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        groups.setdefault(document[key], []).extend(document["records"])
    return {
        name: analyze_candidate_differentiation_metrics(records)
        for name, records in sorted(groups.items())
    }


def analyze_differentiation_correlations(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    definitions = {
        "position_variance_vs_wall_concentration": (
            lambda record: _differentiation_value(record, "normalized_center_position_variance"),
            lambda record: _nested_finite(record, "opening_quality_metrics", "distribution", "maximum_wall_concentration_ratio"),
        ),
        "wall_coverage_variance_vs_count_gini": (
            lambda record: _differentiation_value(record, "coverage_variance"),
            lambda record: _nested_finite(record, "opening_quality_metrics", "distribution", "gini_coefficient"),
        ),
        "width_cv_vs_area_cv": (
            lambda record: _differentiation_value(record, "width_coefficient_of_variation"),
            lambda record: _differentiation_value(record, "area_coefficient_of_variation"),
        ),
        "collision_pair_ratio_vs_maximum_overlap": (
            lambda record: _differentiation_value(record, "overlap_pair_ratio"),
            lambda record: _nested_finite(record, "opening_quality_metrics", "collision", "maximum_overlap_ratio"),
        ),
    }
    result = {}
    for name, (left_getter, right_getter) in definitions.items():
        pairs = []
        for record in records:
            left = left_getter(record)
            right = right_getter(record)
            if left is not None and right is not None:
                pairs.append((left, right))
        correlation = _pearson_correlation(pairs)
        result[name] = {
            "pair_count": len(pairs),
            "pearson_correlation": correlation,
            "status": "CALCULATED" if correlation is not None else "NOT_CALCULATED",
            "purpose": "DIAGNOSTIC_ONLY",
        }
    return result


def analyze_candidate_quality_correlations(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    definitions: dict[
        str,
        tuple[
            Callable[[dict[str, Any]], float | None],
            Callable[[dict[str, Any]], float | None],
            str,
        ],
    ] = {
        "aspect_ratio_vs_normalized_compactness": (
            lambda record: _nested_finite(
                record, "quality_metrics", "aspect_ratio"
            ),
            lambda record: _nested_finite(
                record,
                "candidate_quality_metrics",
                "footprint",
                "normalized_compactness",
            ),
            "Existing aspect ratio versus Policy 3 normalized compactness.",
        ),
        "aspect_ratio_vs_footprint_aspect_deviation": (
            lambda record: _nested_finite(
                record, "quality_metrics", "aspect_ratio"
            ),
            lambda record: _nested_finite(
                record,
                "candidate_quality_metrics",
                "footprint",
                "footprint_aspect_deviation",
            ),
            "Existing aspect ratio versus logarithmic aspect deviation.",
        ),
        "footprint_area_vs_perimeter_to_area_ratio": (
            lambda record: _nested_finite(
                record, "quality_metrics", "footprint_area"
            ),
            lambda record: _nested_finite(
                record,
                "candidate_quality_metrics",
                "footprint",
                "perimeter_to_area_ratio_per_mm",
            ),
            "Existing footprint area versus perimeter-to-area ratio.",
        ),
        "opening_completeness_vs_validation": (
            lambda record: _nested_finite(
                record,
                "candidate_quality_metrics",
                "opening_assignment",
                "opening_geometry_completeness_ratio",
            ),
            lambda record: (
                1.0
                if record["final_validation_status"] == "VALID"
                else (
                    0.0
                    if record["final_validation_status"] == "INVALID"
                    else None
                )
            ),
            "Validation encoding is VALID=1 and INVALID=0.",
        ),
        "wall_assignment_coverage_vs_opening_metric_status": (
            lambda record: _nested_finite(
                record,
                "candidate_quality_metrics",
                "opening_assignment",
                "wall_assignment_coverage_ratio",
            ),
            lambda record: {
                "COMPLETE": 1.0,
                "PARTIAL": 0.5,
                "NOT_CALCULATED": 0.0,
            }.get(
                (
                    record["opening_quality_metrics"].get("calculation_status")
                    if record["opening_quality_metrics"]
                    else None
                )
            ),
            (
                "Opening Metric status encoding is COMPLETE=1, PARTIAL=0.5, "
                "NOT_CALCULATED=0."
            ),
        ),
    }
    result = {}
    for name, (x_getter, y_getter, note) in definitions.items():
        pairs = []
        for record in records:
            x_value = x_getter(record)
            y_value = y_getter(record)
            if x_value is not None and y_value is not None:
                pairs.append((x_value, y_value))
        correlation = _pearson_correlation(pairs)
        result[name] = {
            "pair_count": len(pairs),
            "pearson_correlation": correlation,
            "status": (
                "CALCULATED" if correlation is not None else "NOT_CALCULATED"
            ),
            "purpose": "DIAGNOSTIC_ONLY",
            "note": note,
        }
    return result


def _known_status_distribution(
    records: list[dict[str, Any]],
    key: str,
) -> dict[str, int]:
    counts = Counter(record[key] for record in records)
    distribution = {
        status: counts[status] for status in KNOWN_SCORE_STATUSES
    }
    distribution["UNKNOWN"] = sum(
        count
        for status, count in counts.items()
        if status not in KNOWN_SCORE_STATUSES
    )
    return distribution


def _validation_distribution(
    records: list[dict[str, Any]],
) -> dict[str, int]:
    counts = Counter(record["final_validation_status"] for record in records)
    return {
        "VALID": counts["VALID"],
        "INVALID": counts["INVALID"],
        "OTHER_OR_UNKNOWN": sum(
            count
            for status, count in counts.items()
            if status not in ("VALID", "INVALID")
        ),
    }


def analyze_opening_schema_versions(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        metrics = record["opening_quality_metrics"]
        if not metrics:
            version = "unavailable"
        else:
            raw_version = metrics.get("opening_quality_metrics_schema_version")
            version = (
                raw_version
                if isinstance(raw_version, str) and raw_version
                else "unversioned"
            )
        groups.setdefault(version, []).append(record)
    return {
        version: {
            "candidate_count": len(version_records),
            "analysis": analyze_opening_quality(version_records),
        }
        for version, version_records in sorted(groups.items())
    }


def _raw_status_distribution(
    records: list[dict[str, Any]],
    key: str,
    categories: tuple[str, ...],
) -> dict[str, int]:
    counts = Counter(record[key] for record in records)
    return {category: counts[category] for category in categories}


def _repair_distribution(
    records: list[dict[str, Any]],
) -> dict[str, int]:
    counts = Counter(record["repair_category"] for record in records)
    return {
        category: counts[category]
        for category in (
            "WITHOUT_REPAIR",
            "AFTER_REPAIR",
            "NOT_NEEDED",
            "UNKNOWN",
        )
    }


def analyze_statuses(records: list[dict[str, Any]]) -> dict[str, Any]:
    raw_repair = _raw_status_distribution(
        records,
        "raw_repair_status",
        RAW_REPAIR_STATUSES,
    )
    normalized_repair = _repair_distribution(records)
    raw_validation = _raw_status_distribution(
        records,
        "raw_validation_status",
        RAW_VALIDATION_STATUSES,
    )
    return {
        "raw_repair_status_distribution": raw_repair,
        "normalized_repair_status_distribution": normalized_repair,
        "raw_validation_status_distribution": raw_validation,
        "repair_success_candidate_count": raw_repair["SUCCEEDED"],
        "repair_failed_candidate_count": raw_repair["FAILED"],
        "repair_not_needed_candidate_count": raw_repair["NOT_NEEDED"],
        "repair_not_applicable_candidate_count": raw_repair["NOT_APPLICABLE"],
        "repair_unknown_candidate_count": sum(
            raw_repair[category]
            for category in ("UNKNOWN", "absent", "null", "unsupported")
        ),
    }


def analyze_status_groups(
    documents: list[dict[str, Any]],
    key: str,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        groups.setdefault(document[key], []).extend(document["records"])
    return {
        name: {
            "candidate_count": len(records),
            **analyze_statuses(records),
        }
        for name, records in sorted(groups.items())
    }


def analyze_status_by_session(
    documents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "source_file": document["source_file"],
            "model_id": document["model_id"],
            "prompt_id": document["prompt_id"],
            "candidate_count": len(document["records"]),
            **analyze_statuses(document["records"]),
        }
        for document in documents
        if document["session_analyzable"]
    ]


def _documents_for_version(
    documents: list[dict[str, Any]],
    version: str,
) -> list[dict[str, Any]]:
    filtered = []
    for document in documents:
        records = [
            record
            for record in document["records"]
            if record["quality_score_version"] == version
        ]
        if records:
            filtered.append({**document, "records": records})
    return filtered


def analyze_version_partition(
    version: str,
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    version_documents = _documents_for_version(documents, version)
    records = [
        record
        for document in version_documents
        for record in document["records"]
    ]
    score_distribution = analyze_score_distribution(records)
    breakdown_analysis, malformed_breakdown_indexes = analyze_breakdowns(
        records, len(records)
    )
    malformed_record_indexes = {
        index for index, record in enumerate(records) if record["malformed"]
    }
    malformed_count = len(
        malformed_record_indexes | malformed_breakdown_indexes
    )
    status_analysis = analyze_statuses(records)
    return {
        "candidates": {
            "total": len(records),
            "scored": int(score_distribution["count"]),
            "unscored": len(records) - int(score_distribution["count"]),
        },
        "status_distribution": _known_status_distribution(
            records, "quality_score_status"
        ),
        "metrics_status_distribution": _known_status_distribution(
            records, "quality_metrics_status"
        ),
        "validation_distribution": _validation_distribution(records),
        "repair_distribution": _repair_distribution(records),
        **status_analysis,
        "score_distribution": score_distribution,
        "concentration": analyze_concentration(score_distribution),
        "session_ties": analyze_session_ties(version_documents),
        "selection_observation": analyze_selection_relationship(
            version_documents, records
        ),
        "breakdown_analysis": breakdown_analysis,
        "warning_analysis": analyze_warnings(
            records, malformed_record_count=malformed_count
        ),
        "opening_quality_analysis": analyze_opening_quality(records),
        "candidate_quality_metrics_analysis": (
            analyze_candidate_quality_metrics(records)
        ),
    }


def build_analysis_report(
    paths: list[Path],
    *,
    generated_at: str | None = None,
    cwd: Path | None = None,
) -> dict[str, Any]:
    documents, failed_files = load_candidate_records(paths, cwd=cwd)
    records = [record for document in documents for record in document["records"]]
    total_records = len(records)
    status_distribution = _known_status_distribution(
        records, "quality_score_status"
    )
    metrics_status_distribution = _known_status_distribution(
        records, "quality_metrics_status"
    )

    validation_distribution = _validation_distribution(records)
    repair_distribution = _repair_distribution(records)
    status_analysis = analyze_statuses(records)

    score_distribution = analyze_score_distribution(records)
    version_counts = Counter(record["quality_score_version"] for record in records)
    score_version_distribution = {
        version: version_counts[version] for version in sorted(version_counts)
    }
    score_distributions_by_version = {
        version: analyze_score_distribution(
            [
                record
                for record in records
                if record["quality_score_version"] == version
            ]
        )
        for version in sorted(version_counts)
    }
    analysis_by_score_version = {
        version: analyze_version_partition(version, documents)
        for version in sorted(version_counts)
    }
    opening_quality_by_session = [
        {
            "source_file": document["source_file"],
            "analysis": analyze_opening_quality(document["records"]),
        }
        for document in documents
        if document["session_analyzable"]
    ]
    model_distribution = Counter()
    prompt_distribution = Counter()
    for document in documents:
        model_distribution[document["model_id"]] += len(document["records"])
        prompt_distribution[document["prompt_id"]] += len(document["records"])
    opening_schema_versions = Counter()
    candidate_metric_schema_versions = Counter()
    differentiation_schema_versions = Counter()
    for record in records:
        metrics = record["opening_quality_metrics"]
        if metrics:
            version = metrics.get("opening_quality_metrics_schema_version")
            opening_schema_versions[
                version
                if isinstance(version, str) and version
                else "unversioned"
            ] += 1
        candidate_metrics = record["candidate_quality_metrics"]
        if candidate_metrics:
            version = candidate_metrics.get(
                "candidate_quality_metrics_schema_version"
            )
            candidate_metric_schema_versions[
                version
                if isinstance(version, str) and version
                else "unversioned"
            ] += 1
        differentiation_metrics = record["candidate_differentiation_metrics"]
        if differentiation_metrics:
            version = differentiation_metrics.get(
                "candidate_differentiation_metrics_schema_version"
            )
            differentiation_schema_versions[
                version
                if isinstance(version, str) and version
                else "unversioned"
            ] += 1
    breakdown_analysis, malformed_breakdown_indexes = analyze_breakdowns(
        records, total_records
    )
    malformed_record_indexes = {
        index for index, record in enumerate(records) if record["malformed"]
    }
    malformed_records = len(
        malformed_record_indexes | malformed_breakdown_indexes
    )

    identities = [record["identity"] for record in records if record["identity"]]
    identity_counts = Counter(identities)
    possible_duplicates = sum(count - 1 for count in identity_counts.values() if count > 1)
    if not identities:
        duplicate_status = "INSUFFICIENT_IDENTIFIERS"
    elif possible_duplicates:
        duplicate_status = "POSSIBLE_DUPLICATES_FOUND"
    else:
        duplicate_status = "NO_IDENTIFIABLE_DUPLICATES"

    analysis_warnings: list[str] = []
    if failed_files:
        analysis_warnings.append(
            f"{len(failed_files)} input file(s) could not be processed."
        )
    if score_distribution["count"] == 0:
        analysis_warnings.append("No finite numeric quality scores were available.")
    files_without_boundary = sum(not doc["session_analyzable"] for doc in documents)
    if files_without_boundary:
        analysis_warnings.append(
            f"{files_without_boundary} file(s) lacked a reliable session boundary and "
            "were excluded from session and selection comparisons."
        )
    if possible_duplicates:
        analysis_warnings.append(
            f"{possible_duplicates} possible duplicate candidate record(s) were "
            "detected and retained."
        )
    if malformed_records:
        analysis_warnings.append(
            f"{malformed_records} malformed candidate record(s) contained fields "
            "that were excluded from affected calculations."
        )
    versioned_majors = {
        version.split(".", 1)[0]
        for version in version_counts
        if version != "unversioned"
    }
    comparison_groups = {
        score_comparison_group(version) for version in version_counts
    }
    score_distribution_comparability = (
        "COMPARABLE_WITHIN_MAJOR_VERSION"
        if len(comparison_groups) <= 1
        else "MIXED_VERSIONS_NOT_DIRECTLY_COMPARABLE"
    )
    if len(versioned_majors) > 1:
        analysis_warnings.append(
            "Multiple quality score major versions are present; compare their "
            "version-specific distributions separately."
        )
    if "unversioned" in version_counts and len(version_counts) > 1:
        analysis_warnings.append(
            "Versioned and unversioned quality scores are both present; no version "
            "was inferred for legacy records."
        )
    if len(opening_schema_versions) > 1:
        analysis_warnings.append(
            "Multiple opening quality Metric schema versions are present; "
            "compare version-specific records separately."
        )
    if len(candidate_metric_schema_versions) > 1:
        analysis_warnings.append(
            "Multiple candidate quality Metric schema versions are present; "
            "compare version-specific records separately."
        )
    if len(differentiation_schema_versions) > 1:
        analysis_warnings.append(
            "Multiple candidate differentiation Metric schema versions are "
            "present; compare version-specific records separately."
        )

    return {
        "analysis_version": ANALYSIS_VERSION,
        "generated_at": generated_at or utc_now(),
        "inputs": {
            "total_input_files": len(paths),
            "successfully_parsed_files": len(documents),
            "failed_file_count": len(failed_files),
            "failed_files": failed_files,
            "duplicate_detection_status": duplicate_status,
            "possible_duplicate_candidate_records": possible_duplicates,
        },
        "candidates": {
            "total": total_records,
            "scored": int(score_distribution["count"]),
            "unscored": total_records - int(score_distribution["count"]),
        },
        "status_distribution": status_distribution,
        "metrics_status_distribution": metrics_status_distribution,
        "validation_distribution": validation_distribution,
        "repair_distribution": repair_distribution,
        **status_analysis,
        "status_analysis_by_model": analyze_status_groups(
            documents, "model_id"
        ),
        "status_analysis_by_prompt": analyze_status_groups(
            documents, "prompt_id"
        ),
        "status_analysis_by_session": analyze_status_by_session(documents),
        "model_distribution": dict(sorted(model_distribution.items())),
        "prompt_distribution": dict(sorted(prompt_distribution.items())),
        "score_version_distribution": score_version_distribution,
        "score_distributions_by_version": score_distributions_by_version,
        "analysis_by_score_version": analysis_by_score_version,
        "score_distribution_comparability": score_distribution_comparability,
        "combined_score_distribution_usage": (
            "DIAGNOSTIC_ONLY_USE_VERSION_PARTITIONS_FOR_COMPARISON"
            if len(comparison_groups) > 1
            else "COMPARABLE"
        ),
        "score_distribution": score_distribution,
        "concentration": analyze_concentration(score_distribution),
        "session_ties": analyze_session_ties(documents),
        "selection_observation": analyze_selection_relationship(
            documents, records
        ),
        "breakdown_analysis": breakdown_analysis,
        "warning_analysis": analyze_warnings(
            records, malformed_record_count=malformed_records
        ),
        "opening_quality_analysis": analyze_opening_quality(records),
        "opening_quality_by_session": opening_quality_by_session,
        "opening_quality_session_variation": analyze_opening_session_variation(
            documents
        ),
        "opening_quality_by_model": analyze_opening_groups(
            documents, "model_id"
        ),
        "opening_quality_by_prompt": analyze_opening_groups(
            documents, "prompt_id"
        ),
        "opening_quality_by_schema_version": (
            analyze_opening_schema_versions(records)
        ),
        "candidate_quality_metrics_analysis": (
            analyze_candidate_quality_metrics(records)
        ),
        "candidate_quality_metrics_by_session": [
            {
                "source_file": document["source_file"],
                "analysis": analyze_candidate_quality_metrics(
                    document["records"]
                ),
            }
            for document in documents
            if document["session_analyzable"]
        ],
        "candidate_quality_metrics_session_variation": (
            analyze_candidate_quality_session_variation(documents)
        ),
        "candidate_quality_metrics_by_model": (
            analyze_candidate_quality_groups(documents, "model_id")
        ),
        "candidate_quality_metrics_by_prompt": (
            analyze_candidate_quality_groups(documents, "prompt_id")
        ),
        "candidate_quality_metrics_by_schema_version": (
            analyze_candidate_quality_schema_versions(records)
        ),
        "candidate_quality_metrics_correlations": (
            analyze_candidate_quality_correlations(records)
        ),
        "candidate_differentiation_metrics_analysis": (
            analyze_candidate_differentiation_metrics(records)
        ),
        "candidate_differentiation_metrics_by_session": [
            {
                "source_file": document["source_file"],
                "analysis": analyze_candidate_differentiation_metrics(
                    document["records"]
                ),
            }
            for document in documents
            if document["session_analyzable"]
        ],
        "candidate_differentiation_metrics_session_variation": (
            analyze_differentiation_session_variation(documents)
        ),
        "candidate_differentiation_metrics_by_model": (
            analyze_differentiation_groups(documents, "model_id")
        ),
        "candidate_differentiation_metrics_by_prompt": (
            analyze_differentiation_groups(documents, "prompt_id")
        ),
        "candidate_differentiation_metrics_by_schema_version": {
            version: analyze_candidate_differentiation_metrics(
                [
                    record
                    for record in records
                    if (
                        record.get("candidate_differentiation_metrics", {}).get(
                            "candidate_differentiation_metrics_schema_version"
                        )
                        if record.get("candidate_differentiation_metrics")
                        else "unavailable"
                    )
                    == version
                ]
            )
            for version in sorted(
                set(differentiation_schema_versions) | {"unavailable"}
            )
        },
        "candidate_differentiation_metrics_correlations": (
            analyze_differentiation_correlations(records)
        ),
        "candidate_fingerprint_diversity": (
            analyze_candidate_fingerprint_diversity(documents)
        ),
        "generation_condition_comparison": analyze_generation_conditions(
            documents
        ),
        "policy3_score_analysis": analyze_policy3_scores(documents),
        "reproducibility_metadata": {
            "input_order": "sorted_path_then_saved_candidate_order",
            "output_group_order": "lexicographically_sorted",
            "percentile_method": (
                "linear interpolation at index (n - 1) * percentile"
            ),
            "saved_scores_recalculated": False,
            "opening_metrics_recalculated": False,
            "candidate_quality_metrics_recalculated": False,
            "candidate_differentiation_metrics_recalculated": False,
            "candidate_fingerprints_recalculated": False,
        },
        "analysis_warnings": analysis_warnings,
    }


def print_analysis_summary(report: dict[str, Any]) -> str:
    inputs = report["inputs"]
    candidates = report["candidates"]
    statuses = report["status_distribution"]
    scores = report["score_distribution"]
    concentration = report["concentration"]
    ties = report["session_ties"]
    selection = report["selection_observation"]
    versions = report["score_version_distribution"]
    opening_quality = report["opening_quality_analysis"]
    candidate_quality = report["candidate_quality_metrics_analysis"]
    differentiation = report["candidate_differentiation_metrics_analysis"]
    differentiation_sessions = report[
        "candidate_differentiation_metrics_session_variation"
    ]
    raw_repairs = report["raw_repair_status_distribution"]
    raw_validations = report["raw_validation_status_distribution"]
    fingerprint_sessions = report["candidate_fingerprint_diversity"]["sessions"]
    policy3_scores = report["policy3_score_analysis"]
    policy3_ties = policy3_scores["tie_analysis"]
    policy3_selection = policy3_scores["selected_vs_highest"]

    def display(value: Any) -> str:
        return "N/A" if value is None else str(value)

    lines = [
        "Candidate Quality Score Analysis",
        "",
        f"Input files: {inputs['total_input_files']}",
        f"Parsed files: {inputs['successfully_parsed_files']}",
        f"Failed files: {inputs['failed_file_count']}",
        f"Candidate records: {candidates['total']}",
        f"Scored: {candidates['scored']}",
        (
            "Score versions: "
            + ", ".join(
                f"{version}={count}" for version, count in versions.items()
            )
        ),
        f"Complete: {statuses['COMPLETE']}",
        f"Partial: {statuses['PARTIAL']}",
        f"Not calculated: {statuses['NOT_CALCULATED']}",
        f"Fingerprint sessions: {len(fingerprint_sessions)}",
        (
            "Sessions with raw diversity: "
            f"{sum(item['analysis']['unique_raw_fingerprint_count'] > 1 for item in fingerprint_sessions)}"
        ),
        (
            "Sessions with structural diversity: "
            f"{sum(item['analysis']['unique_structural_fingerprint_count'] > 1 for item in fingerprint_sessions)}"
        ),
        (
            "Raw repair statuses: "
            + ", ".join(
                f"{status}={count}"
                for status, count in raw_repairs.items()
            )
        ),
        (
            "Raw validation statuses: "
            + ", ".join(
                f"{status}={count}"
                for status, count in raw_validations.items()
            )
        ),
        "",
        "Score:",
        f"Minimum: {display(scores['minimum'])}",
        f"Maximum: {display(scores['maximum'])}",
        f"Mean: {display(scores['mean'])}",
        f"Median: {display(scores['median'])}",
        f"Mode: {display(scores['mode_scores'])}",
        f"Standard deviation: {display(scores['standard_deviation'])}",
        f"Unique scores: {scores['unique_score_count']}",
        f"100-point rate: {display(concentration['score_100_rate'])}",
        f"Most common score: {display(concentration['most_common_score'])}",
        (
            "Most common score rate: "
            f"{display(concentration['most_common_score_rate'])}"
        ),
        "",
        "Sessions:",
        f"Sessions analyzed: {ties['sessions_analyzed']}",
        f"Top-score ties: {ties['sessions_with_top_score_tie']}",
        f"Top-score tie rate: {display(ties['top_score_tie_rate'])}",
        (
            "All scores equal: "
            f"{ties['sessions_where_all_scored_candidates_equal']}"
        ),
        (
            "All scores equal rate: "
            f"{display(ties['all_candidates_equal_session_rate'])}"
        ),
        "",
        "Selection observation:",
        f"Selected candidates: {selection['selected_candidate_count']}",
        (
            "Selected was highest: "
            f"{selection['sessions_where_selected_had_highest_score']}"
        ),
        (
            "Selected was not highest: "
            f"{selection['sessions_where_selected_did_not_have_highest_score']}"
        ),
        (
            "Selected tied for highest: "
            f"{selection['sessions_where_selected_tied_for_highest_score']}"
        ),
        (
            "Comparison unavailable: "
            f"{selection['sessions_where_comparison_not_possible']}"
        ),
        (
            "Selected/highest agreement rate: "
            f"{display(selection['selected_highest_agreement_rate'])}"
        ),
        "",
        "Opening quality:",
        (
            "Candidates analyzed: "
            f"{opening_quality['candidates_with_opening_quality_metrics']}"
        ),
        (
            "Exact duplicate pairs: "
            f"{opening_quality['collision_totals']['exact_duplicate_pair_count']}"
        ),
        (
            "Overlapping pairs: "
            f"{opening_quality['collision_totals']['overlapping_pair_count']}"
        ),
        (
            "Collision detection rate (all opening quality records): "
            f"{display(opening_quality['collision_detection_rate'])}"
        ),
        (
            "Collision-calculable candidates: "
            f"{opening_quality['collision_calculable_candidate_count']}"
        ),
        (
            "Collision detection rate (calculable candidates): "
            f"{display(opening_quality['collision_detection_rate_among_calculable'])}"
        ),
        (
            "Overlap area p25/p75/p90: "
            f"{display(opening_quality['collision_severity_statistics']['total_overlap_area']['p25'])}"
            " / "
            f"{display(opening_quality['collision_severity_statistics']['total_overlap_area']['p75'])}"
            " / "
            f"{display(opening_quality['collision_severity_statistics']['total_overlap_area']['p90'])}"
        ),
        "",
        "Policy 3 foundation quality:",
        (
            "Candidates analyzed: "
            f"{candidate_quality['candidates_with_candidate_quality_metrics']}"
        ),
        f"Constant Metrics: {display(candidate_quality['constant_metrics'])}",
        (
            "Zero-variance Metrics: "
            f"{display(candidate_quality['zero_variance_metrics'])}"
        ),
        "",
        "Candidate differentiation quality:",
        (
            "Candidates analyzed: "
            f"{differentiation['candidates_with_differentiation_metrics']}"
        ),
        (
            "Comparable sessions: "
            f"{differentiation_sessions['comparable_session_count']}"
        ),
        (
            "Sessions with differences: "
            f"{differentiation_sessions['sessions_with_any_difference']}"
        ),
        (
            "Difference session rate: "
            f"{display(differentiation_sessions['difference_session_rate'])}"
        ),
        f"Zero-variance Metrics: {display(differentiation['zero_variance_metrics'])}",
        (
            "Near-zero-variance Metrics: "
            f"{display(differentiation['near_zero_variance_metrics'])}"
        ),
        "",
        "Policy 3 shadow Score (diagnostic; not used for Selection):",
        f"Candidates: {policy3_scores['candidate_count']}",
        f"Scored: {policy3_scores['scored_candidate_count']}",
        f"Not scored: {policy3_scores['not_scored_candidate_count']}",
        (
            "Top-score tie rate: "
            f"{display(policy3_ties['top_score_tie_rate'])}"
        ),
        (
            "All-candidates-equal rate: "
            f"{display(policy3_ties['all_candidates_equal_rate'])}"
        ),
        (
            "Selected/highest agreement rate: "
            f"{display(policy3_selection['agreement_rate'])}"
        ),
        "Policy 3 shadow score is not production and is not used for Selection.",
        "",
        "Warnings:",
    ]
    lines.extend(
        f"- {warning}" for warning in report["analysis_warnings"]
    )
    if not report["analysis_warnings"]:
        lines.append("- None")
    return "\n".join(lines)


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze saved ArchSeed candidate quality scores."
    )
    parser.add_argument("paths", nargs="*", help="Candidate session or summary JSON.")
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Input path or glob pattern. May be repeated.",
    )
    parser.add_argument("--output", type=Path, help="Optional analysis JSON path.")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    now: Callable[[], str] = utc_now,
) -> int:
    args = build_parser().parse_args(argv)
    patterns = [*args.paths, *args.input]
    if not patterns:
        print("Score analysis failed: no input files were provided.", file=sys.stderr)
        return 1

    paths = expand_input_paths(patterns)
    report = build_analysis_report(paths, generated_at=now())
    if args.output is not None:
        write_report(args.output, report)
        print(f"WROTE ANALYSIS: {args.output}")
    print(print_analysis_summary(report))

    parsed = int(report["inputs"]["successfully_parsed_files"])
    failed = int(report["inputs"]["failed_file_count"])
    if parsed == 0:
        return 1
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
