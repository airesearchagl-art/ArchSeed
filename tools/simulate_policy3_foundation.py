from __future__ import annotations

import argparse
import glob
import json
import math
import statistics
from pathlib import Path
from typing import Any, Callable


PROPOSED_POLICY_VERSION = "3.0-draft"


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def _metric(candidate: dict[str, Any], group: str, field: str) -> float | None:
    metrics = candidate.get("candidate_quality_metrics")
    if not isinstance(metrics, dict):
        return None
    group_value = metrics.get(group)
    if not isinstance(group_value, dict):
        return None
    return _finite(group_value.get(field))


def _geometry_score(candidate: dict[str, Any]) -> float | None:
    compactness = _metric(candidate, "footprint", "normalized_compactness")
    deviation = _metric(candidate, "footprint", "footprint_aspect_deviation")
    if compactness is None or deviation is None:
        return None
    compactness_points = 50.0 * max(0.0, min(1.0, compactness))
    aspect_points = 50.0 * math.exp(-deviation)
    return compactness_points + aspect_points


def _proposal_a(candidate: dict[str, Any]) -> float | None:
    return _geometry_score(candidate)


def _proposal_b(candidate: dict[str, Any]) -> float | None:
    geometry = _geometry_score(candidate)
    completeness = _metric(
        candidate, "opening_assignment", "opening_geometry_completeness_ratio"
    )
    wall_coverage = _metric(
        candidate, "opening_assignment", "wall_assignment_coverage_ratio"
    )
    if geometry is None or completeness is None or wall_coverage is None:
        return None
    return geometry * 0.6 + completeness * 20.0 + wall_coverage * 20.0


def _proposal_c(candidate: dict[str, Any]) -> float | None:
    geometry = _geometry_score(candidate)
    if geometry is None:
        return None
    metrics = candidate.get("candidate_quality_metrics", {})
    opening = candidate.get("opening_quality_metrics", {})
    warnings = metrics.get("warnings", []) if isinstance(metrics, dict) else []
    opening_warnings = (
        opening.get("warnings", []) if isinstance(opening, dict) else []
    )
    deterministic_warning_count = sum(
        isinstance(item, dict) and isinstance(item.get("code"), str)
        for item in [*warnings, *opening_warnings]
    )
    return _clamp(geometry - min(deterministic_warning_count, 4) * 5.0)


PROPOSALS: dict[str, Callable[[dict[str, Any]], float | None]] = {
    "gate_geometry_continuous": _proposal_a,
    "gate_geometry_data_integrity": _proposal_b,
    "gate_warning_penalty": _proposal_c,
}


def simulate(documents: list[dict[str, Any]]) -> dict[str, Any]:
    proposal_results = {}
    for name, scorer in PROPOSALS.items():
        scores = []
        comparable_sessions = sessions_with_difference = 0
        for document in documents:
            session_scores = []
            for candidate in document.get("candidates", []):
                if not isinstance(candidate, dict):
                    continue
                if candidate.get("final_validation_status") != "VALID":
                    continue
                score = scorer(candidate)
                if score is not None:
                    score = round(_clamp(score), 6)
                    scores.append(score)
                    session_scores.append(score)
            if len(session_scores) >= 2:
                comparable_sessions += 1
                sessions_with_difference += int(len(set(session_scores)) > 1)
        proposal_results[name] = {
            "candidate_count": len(scores),
            "minimum": min(scores) if scores else None,
            "maximum": max(scores) if scores else None,
            "mean": statistics.fmean(scores) if scores else None,
            "median": statistics.median(scores) if scores else None,
            "population_standard_deviation": (
                statistics.pstdev(scores) if scores else None
            ),
            "unique_score_count": len(set(scores)),
            "score_100_rate": (
                sum(score == 100 for score in scores) / len(scores)
                if scores
                else None
            ),
            "comparable_session_count": comparable_sessions,
            "sessions_with_score_difference": sessions_with_difference,
            "session_difference_rate": (
                sessions_with_difference / comparable_sessions
                if comparable_sessions
                else None
            ),
        }
    return {
        "design_only": True,
        "proposed_policy_version": PROPOSED_POLICY_VERSION,
        "source_metric_schema_versions": {
            "candidate_quality_metrics_schema_version": "2.0",
            "geometry_quality_metrics_schema_version": "1.0",
            "footprint_quality_metrics_schema_version": "1.0",
        },
        "not_for_selection": True,
        "not_for_ranking": True,
        "saved_scores_recalculated": False,
        "proposals": proposal_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run design-only Policy 3 foundation score trials."
    )
    parser.add_argument("sessions", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    paths = []
    for value in args.sessions:
        matches = [Path(path) for path in glob.glob(str(value), recursive=True)]
        paths.extend(matches or [value])
    documents = [
        payload
        for path in sorted(paths, key=lambda item: item.as_posix())
        if isinstance(
            payload := json.loads(path.read_text(encoding="utf-8")),
            dict,
        )
    ]
    report = simulate(documents)
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
