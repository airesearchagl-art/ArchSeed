from __future__ import annotations

import json
from collections import Counter
from typing import Any

FINGERPRINT_KEYS = ("raw", "structural", "coarse")


def generation_condition_id(metadata: Any) -> str:
    if not isinstance(metadata, dict):
        return "unavailable"
    explicit = metadata.get("generation_condition_id")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    selected = {
        key: metadata.get(key, "unknown")
        for key in (
            "temperature",
            "top_p",
            "seed_strategy",
            "candidate_variation_strategy",
        )
    }
    if not metadata:
        return "unavailable"
    return "legacy:" + json.dumps(selected, sort_keys=True, separators=(",", ":"))


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _json_equal(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True, separators=(",", ":")) == json.dumps(
        right, sort_keys=True, separators=(",", ":")
    )


def _session(document: dict[str, Any]) -> dict[str, Any]:
    records = document.get("records", [])
    candidate_count = len(records)
    valid_count = sum(
        record.get("final_validation_status") == "VALID" for record in records
    )
    repair_attempted_count = sum(
        record.get("raw_repair_status") in {"SUCCEEDED", "FAILED"}
        or (isinstance(record.get("repair_attempts"), int) and record["repair_attempts"] > 0)
        for record in records
    )
    repair_success_count = sum(
        record.get("raw_repair_status") == "SUCCEEDED" for record in records
    )
    malformed_count = sum(
        bool(record.get("malformed"))
        or record.get("generation_error_category")
        in {"JSONExtractionError", "JSONDecodeError"}
        for record in records
    )
    pair_count = candidate_count * (candidate_count - 1) // 2
    unique_counts: dict[str, int] = {}
    all_equal: dict[str, bool | None] = {}
    available_counts: dict[str, int] = {}
    identical_pairs: dict[str, int] = {}
    comparable_pairs: dict[str, int] = {}
    for name in FINGERPRINT_KEYS:
        key = f"{name}_fingerprint"
        values = [
            record.get("candidate_fingerprints", {}).get(key)
            for record in records
            if isinstance(record.get("candidate_fingerprints"), dict)
            and isinstance(record["candidate_fingerprints"].get(key), str)
        ]
        available_counts[name] = len(values)
        unique_counts[name] = len(set(values))
        comparable_pairs[name] = len(values) * (len(values) - 1) // 2
        identical_pairs[name] = sum(
            left == right
            for index, left in enumerate(values)
            for right in values[index + 1 :]
        )
        all_equal[name] = len(set(values)) == 1 if len(values) >= 2 else None

    differentiation_comparable = differentiation_different = 0
    opening_comparable = opening_different = 0
    for index, left in enumerate(records):
        for right in records[index + 1 :]:
            left_diff = left.get("candidate_differentiation_metrics")
            right_diff = right.get("candidate_differentiation_metrics")
            if isinstance(left_diff, dict) and left_diff and isinstance(right_diff, dict) and right_diff:
                differentiation_comparable += 1
                differentiation_different += int(not _json_equal(left_diff, right_diff))
            left_opening = left.get("opening_quality_metrics")
            right_opening = right.get("opening_quality_metrics")
            if isinstance(left_opening, dict) and left_opening and isinstance(right_opening, dict) and right_opening:
                opening_comparable += 1
                opening_different += int(not _json_equal(left_opening, right_opening))

    metadata = document.get("generation_metadata", {})
    return {
        "source_file": document.get("source_file"),
        "model_id": document.get("model_id", "unreported"),
        "prompt_id": document.get("prompt_id", "unreported"),
        "generation_condition_id": generation_condition_id(metadata),
        "experiment_pair_id": (
            metadata.get("experiment_pair_id")
            if isinstance(metadata, dict)
            and isinstance(metadata.get("experiment_pair_id"), str)
            else "unreported"
        ),
        "candidate_count": candidate_count,
        "valid_count": valid_count,
        "invalid_count": candidate_count - valid_count,
        "valid_rate": _rate(valid_count, candidate_count),
        "repair_attempted_count": repair_attempted_count,
        "repair_success_count": repair_success_count,
        "repair_success_rate": _rate(repair_success_count, repair_attempted_count),
        "malformed_count": malformed_count,
        "malformed_rate": _rate(malformed_count, candidate_count),
        "pair_count": pair_count,
        "fingerprint_available_candidate_count": available_counts,
        "fingerprint_comparable_pair_count": comparable_pairs,
        "fingerprint_unique_count": unique_counts,
        "fingerprint_all_equal": all_equal,
        "fingerprint_identical_pair_count": identical_pairs,
        "differentiation_metric_comparable_pair_count": differentiation_comparable,
        "differentiation_metric_different_pair_count": differentiation_different,
        "opening_metric_comparable_pair_count": opening_comparable,
        "opening_metric_different_pair_count": opening_different,
    }


def _aggregate(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_count = sum(item["candidate_count"] for item in sessions)
    valid_count = sum(item["valid_count"] for item in sessions)
    invalid_count = sum(item["invalid_count"] for item in sessions)
    repair_attempted = sum(item["repair_attempted_count"] for item in sessions)
    repair_success = sum(item["repair_success_count"] for item in sessions)
    malformed = sum(item["malformed_count"] for item in sessions)
    result: dict[str, Any] = {
        "session_count": len(sessions),
        "candidate_count": candidate_count,
        "valid_count": valid_count,
        "invalid_count": invalid_count,
        "valid_rate": _rate(valid_count, candidate_count),
        "invalid_rate": _rate(invalid_count, candidate_count),
        "repair_attempted_candidate_count": repair_attempted,
        "repair_success_count": repair_success,
        "repair_success_rate_among_attempted": _rate(repair_success, repair_attempted),
        "malformed_count": malformed,
        "malformed_rate": _rate(malformed, candidate_count),
    }
    for name in FINGERPRINT_KEYS:
        comparable_sessions = [
            item for item in sessions if item["fingerprint_all_equal"][name] is not None
        ]
        diverse_sessions = sum(
            item["fingerprint_all_equal"][name] is False for item in comparable_sessions
        )
        pair_denominator = sum(
            item["fingerprint_comparable_pair_count"][name] for item in sessions
        )
        identical = sum(item["fingerprint_identical_pair_count"][name] for item in sessions)
        result[f"{name}_diversity"] = {
            "comparable_session_count": len(comparable_sessions),
            "diverse_session_count": diverse_sessions,
            "diverse_session_rate": _rate(diverse_sessions, len(comparable_sessions)),
            "all_candidates_equal_session_count": len(comparable_sessions) - diverse_sessions,
            "all_candidates_equal_session_rate": _rate(
                len(comparable_sessions) - diverse_sessions, len(comparable_sessions)
            ),
            "comparable_pair_count": pair_denominator,
            "identical_pair_count": identical,
            "identical_pair_rate": _rate(identical, pair_denominator),
        }
    for prefix in ("differentiation_metric", "opening_metric"):
        comparable = sum(item[f"{prefix}_comparable_pair_count"] for item in sessions)
        different = sum(item[f"{prefix}_different_pair_count"] for item in sessions)
        result[f"{prefix}_difference"] = {
            "comparable_pair_count": comparable,
            "different_pair_count": different,
            "difference_rate": _rate(different, comparable),
        }
    return result


def _paired_delta(baseline: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    structural_before = baseline["fingerprint_unique_count"]["structural"]
    structural_after = target["fingerprint_unique_count"]["structural"]
    validity_delta = (
        target["valid_rate"] - baseline["valid_rate"]
        if target["valid_rate"] is not None and baseline["valid_rate"] is not None
        else None
    )
    repair_delta = target["repair_success_count"] - baseline["repair_success_count"]
    malformed_delta = target["malformed_count"] - baseline["malformed_count"]
    return {
        "model_id": target["model_id"],
        "prompt_id": target["prompt_id"],
        "experiment_pair_id": target["experiment_pair_id"],
        "baseline_source_file": baseline["source_file"],
        "target_source_file": target["source_file"],
        "structural_unique_count_delta": structural_after - structural_before,
        "diversity_outcome": (
            "improved" if structural_after > structural_before else
            "regressed" if structural_after < structural_before else "unchanged"
        ),
        "valid_rate_delta": validity_delta,
        "validity_outcome": (
            "improved" if validity_delta is not None and validity_delta > 0 else
            "regressed" if validity_delta is not None and validity_delta < 0 else
            "unchanged" if validity_delta == 0 else "unavailable"
        ),
        "repair_success_count_delta": repair_delta,
        "malformed_count_delta": malformed_delta,
    }


def analyze_generation_conditions(
    documents: list[dict[str, Any]], *, baseline_condition_id: str = "baseline"
) -> dict[str, Any]:
    sessions = [_session(document) for document in documents if document.get("session_analyzable")]
    by_condition: dict[str, list[dict[str, Any]]] = {}
    by_model: dict[str, list[dict[str, Any]]] = {}
    by_prompt: dict[str, list[dict[str, Any]]] = {}
    for session in sessions:
        by_condition.setdefault(session["generation_condition_id"], []).append(session)
        by_model.setdefault(session["model_id"], []).append(session)
        by_prompt.setdefault(session["prompt_id"], []).append(session)

    baselines: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    targets: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for session in sessions:
        base_key = (session["model_id"], session["prompt_id"], session["experiment_pair_id"])
        condition = session["generation_condition_id"]
        if condition == baseline_condition_id:
            baselines.setdefault(base_key, []).append(session)
        else:
            targets.setdefault((*base_key, condition), []).append(session)

    paired_by_condition: dict[str, list[dict[str, Any]]] = {}
    unmatched_target = 0
    for (*base_key, condition), condition_sessions in sorted(targets.items()):
        baseline_sessions = baselines.get(tuple(base_key), [])
        pair_count = min(len(baseline_sessions), len(condition_sessions))
        unmatched_target += len(condition_sessions) - pair_count
        paired_by_condition.setdefault(condition, []).extend(
            _paired_delta(baseline_sessions[index], condition_sessions[index])
            for index in range(pair_count)
        )

    paired_summary = {}
    for condition, pairs in sorted(paired_by_condition.items()):
        diversity = Counter(pair["diversity_outcome"] for pair in pairs)
        validity = Counter(pair["validity_outcome"] for pair in pairs)
        paired_summary[condition] = {
            "paired_session_count": len(pairs),
            "diversity_improved_count": diversity["improved"],
            "diversity_regressed_count": diversity["regressed"],
            "diversity_unchanged_count": diversity["unchanged"],
            "validity_improved_count": validity["improved"],
            "validity_regressed_count": validity["regressed"],
            "validity_unchanged_count": validity["unchanged"],
            "repair_success_count_delta": sum(pair["repair_success_count_delta"] for pair in pairs),
            "malformed_count_delta": sum(pair["malformed_count_delta"] for pair in pairs),
            "pairs": pairs,
        }

    return {
        "baseline_condition_id": baseline_condition_id,
        "session_count": len(sessions),
        "candidate_count": sum(item["candidate_count"] for item in sessions),
        "sessions": sessions,
        "by_generation_condition": {
            key: _aggregate(value) for key, value in sorted(by_condition.items())
        },
        "by_model": {key: _aggregate(value) for key, value in sorted(by_model.items())},
        "by_prompt": {key: _aggregate(value) for key, value in sorted(by_prompt.items())},
        "paired_baseline_comparison": {
            "pairing_key": ["model_id", "prompt_id", "experiment_pair_id"],
            "unmatched_target_session_count": unmatched_target,
            "by_target_condition": paired_summary,
        },
    }
