from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any


COMPONENT_NAMES = ("position", "spacing", "dimension_dispersion")


def analyze_pathological_fixtures(
    fixtures: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Preserve diagnostic evidence without treating high scores as quality."""
    output = {}
    for name, candidate in sorted(fixtures.items()):
        opening_metrics = candidate.get("opening_quality_metrics")
        collision = (
            opening_metrics.get("collision", {})
            if isinstance(opening_metrics, dict)
            else {}
        )
        output[name] = {
            "final_validation_status": candidate.get("final_validation_status"),
            "score_policy_status": candidate.get("score_policy_status"),
            "score_status": candidate.get("score_status"),
            "score_total": candidate.get("score_total"),
            "score_gate": candidate.get("score_gate", {}),
            "score_warnings": candidate.get("score_warnings", []),
            "score_components": candidate.get("score_components", {}),
            "collision_status": collision.get("calculation_status"),
            "exact_duplicate_pair_count": collision.get(
                "exact_duplicate_pair_count"
            ),
            "overlapping_pair_count": collision.get("overlapping_pair_count"),
            "opening_metric_warnings": (
                opening_metrics.get("warnings", [])
                if isinstance(opening_metrics, dict)
                else []
            ),
            "high_score_proves_quality": False,
        }
    return {
        "policy_status": "SHADOW",
        "quality_correctness_validated": False,
        "fixture_count": len(output),
        "fixtures": output,
    }


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * percentile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def score_distribution(values: list[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "minimum": min(values) if values else None,
        "maximum": max(values) if values else None,
        "mean": statistics.fmean(values) if values else None,
        "median": statistics.median(values) if values else None,
        "population_standard_deviation": (
            statistics.pstdev(values) if values else None
        ),
        "p25": _percentile(values, 0.25),
        "p75": _percentile(values, 0.75),
        "p90": _percentile(values, 0.90),
        "unique_score_count": len(set(values)),
        "score_100_count": sum(value == 100.0 for value in values),
        "score_100_rate": (
            sum(value == 100.0 for value in values) / len(values)
            if values
            else None
        ),
    }


def _record_score(record: dict[str, Any]) -> float | None:
    if record.get("quality_score_version") != "3.0":
        return None
    return _finite(record.get("score_total"))


def _component_value(record: dict[str, Any], name: str) -> float | None:
    components = record.get("score_components")
    component = components.get(name) if isinstance(components, dict) else None
    return (
        _finite(component.get("weighted_score"))
        if isinstance(component, dict)
        else None
    )


def _group_distribution(
    documents: list[dict[str, Any]], field: str
) -> dict[str, Any]:
    grouped: dict[str, list[float]] = {}
    for document in documents:
        if field == "generation_condition_id":
            metadata = document.get("generation_metadata")
            value = (
                metadata.get(field) if isinstance(metadata, dict) else None
            )
        else:
            value = document.get(field)
        key = value if isinstance(value, str) and value else "unreported"
        grouped.setdefault(key, []).extend(
            score
            for score in (_record_score(record) for record in document["records"])
            if score is not None
        )
    return {
        key: score_distribution(values) for key, values in sorted(grouped.items())
    }


def _record_group_distribution(
    records: list[dict[str, Any]], field: str
) -> dict[str, Any]:
    grouped: dict[str, list[float]] = {}
    for record in records:
        value = record.get(field)
        key = value if isinstance(value, str) and value else "unreported"
        grouped.setdefault(key, [])
        score = _record_score(record)
        if score is not None:
            grouped[key].append(score)
    return {
        key: score_distribution(values) for key, values in sorted(grouped.items())
    }


def _session_analysis(document: dict[str, Any]) -> dict[str, Any]:
    records = document["records"]
    scored = [
        (record, score)
        for record in records
        if (score := _record_score(record)) is not None
    ]
    scores = [score for _record, score in scored]
    highest = max(scores) if scores else None
    highest_records = [record for record, score in scored if score == highest]
    selected = next((record for record in records if record.get("selected")), None)
    selected_score = _record_score(selected) if selected else None
    components = {
        name: [
            value
            for record, _score in scored
            if (value := _component_value(record, name)) is not None
        ]
        for name in COMPONENT_NAMES
    }
    comparable = len(scores) >= 2
    return {
        "source_file": document["source_file"],
        "candidate_count": len(records),
        "scored_candidate_count": len(scores),
        "comparable": comparable,
        "score_variance": statistics.pvariance(scores) if comparable else None,
        "unique_score_count": len(set(scores)),
        "all_candidates_equal": comparable and len(set(scores)) == 1,
        "scores_differ": comparable and len(set(scores)) > 1,
        "top_score": highest,
        "top_score_tie_count": len(highest_records),
        "top_score_tied": comparable and len(highest_records) > 1,
        "selected_score": selected_score,
        "selected_is_highest": (
            selected_score == highest
            if selected_score is not None and highest is not None
            else None
        ),
        "component_within_session_variance": {
            name: statistics.pvariance(values) if len(values) >= 2 else None
            for name, values in components.items()
        },
        "quality_score_used_for_selection": False,
    }


def analyze_policy3_scores(documents: list[dict[str, Any]]) -> dict[str, Any]:
    records = [record for document in documents for record in document["records"]]
    scores = [
        score
        for score in (_record_score(record) for record in records)
        if score is not None
    ]
    v3_records = [
        record for record in records if record.get("quality_score_version") == "3.0"
    ]
    sessions = [
        _session_analysis(document)
        for document in documents
        if document.get("session_analyzable")
        and any(
            record.get("quality_score_version") == "3.0"
            for record in document["records"]
        )
    ]
    comparable = [session for session in sessions if session["comparable"]]
    selected_comparable = [
        session
        for session in comparable
        if session["selected_is_highest"] is not None
    ]
    component_values = {
        name: [
            value
            for record in v3_records
            if (value := _component_value(record, name)) is not None
        ]
        for name in COMPONENT_NAMES
    }
    status_counts = Counter(
        record.get("score_status")
        if isinstance(record.get("score_status"), str)
        else "unreported"
        for record in v3_records
    )
    policy_counts = Counter(
        record.get("scoring_policy_version")
        if isinstance(record.get("scoring_policy_version"), str)
        else "unreported"
        for record in records
    )
    policy_status_counts = Counter(
        record.get("score_policy_status")
        if isinstance(record.get("score_policy_status"), str)
        else "unreported"
        for record in v3_records
    )
    not_scored_reasons = Counter(
        record.get("score_status")
        for record in v3_records
        if record.get("score_status") != "SCORED"
    )
    gate_reason_counts = Counter(
        reason
        for record in v3_records
        if record.get("score_status") != "SCORED"
        for reason in (
            record.get("score_gate", {}).get("reasons", [])
            if isinstance(record.get("score_gate"), dict)
            and isinstance(record.get("score_gate", {}).get("reasons"), list)
            else []
        )
        if isinstance(reason, str)
    )
    return {
        "candidate_count": len(v3_records),
        "scored_candidate_count": len(scores),
        "not_scored_candidate_count": len(v3_records) - len(scores),
        "score_policy_version_distribution": dict(sorted(policy_counts.items())),
        "score_policy_status_distribution": dict(
            sorted(policy_status_counts.items())
        ),
        "score_status_distribution": dict(sorted(status_counts.items())),
        "not_scored_reason_distribution": dict(sorted(not_scored_reasons.items())),
        "gate_reason_distribution": dict(sorted(gate_reason_counts.items())),
        "score_distribution": score_distribution(scores),
        "component_distribution": {
            name: score_distribution(values)
            for name, values in component_values.items()
        },
        "score_by_model": _group_distribution(documents, "model_id"),
        "score_by_prompt": _group_distribution(documents, "prompt_id"),
        "score_by_generation_condition": _group_distribution(
            documents, "generation_condition_id"
        ),
        "score_by_validation_status": _record_group_distribution(
            v3_records, "final_validation_status"
        ),
        "score_by_repair_status": _record_group_distribution(
            v3_records, "raw_repair_status"
        ),
        "session_analysis": sessions,
        "comparable_session_count": len(comparable),
        "tie_analysis": {
            "top_score_tie_count": sum(
                session["top_score_tied"] for session in comparable
            ),
            "top_score_tie_rate": (
                sum(session["top_score_tied"] for session in comparable)
                / len(comparable)
                if comparable
                else None
            ),
            "all_candidates_equal_count": sum(
                session["all_candidates_equal"] for session in comparable
            ),
            "all_candidates_equal_rate": (
                sum(session["all_candidates_equal"] for session in comparable)
                / len(comparable)
                if comparable
                else None
            ),
            "difference_session_count": sum(
                session["scores_differ"] for session in comparable
            ),
            "difference_session_rate": (
                sum(session["scores_differ"] for session in comparable)
                / len(comparable)
                if comparable
                else None
            ),
        },
        "selected_vs_highest": {
            "comparable_session_count": len(selected_comparable),
            "agreement_count": sum(
                session["selected_is_highest"] for session in selected_comparable
            ),
            "agreement_rate": (
                sum(session["selected_is_highest"] for session in selected_comparable)
                / len(selected_comparable)
                if selected_comparable
                else None
            ),
            "quality_score_used_for_selection": False,
        },
        "within_session_score_variance": score_distribution(
            [
                session["score_variance"]
                for session in comparable
                if session["score_variance"] is not None
            ]
        ),
        "component_within_session_variance": {
            name: score_distribution(
                [
                    session["component_within_session_variance"][name]
                    for session in comparable
                    if session["component_within_session_variance"][name] is not None
                ]
            )
            for name in COMPONENT_NAMES
        },
        "v2_vs_v3_comparison": {
            "status": "REQUIRES_SAME_CANDIDATE_OFFLINE_REEVALUATION",
            "v3_policy_status": "SHADOW",
            "quality_correctness_inferred_from_distribution": False,
            "production_ranking_created": False,
        },
    }
