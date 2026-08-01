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


def _metric(candidate: dict[str, Any], component: str, field: str) -> float | None:
    metrics = candidate.get("candidate_differentiation_metrics")
    if not isinstance(metrics, dict) or metrics.get("calculation_status") != "COMPLETE":
        return None
    components = metrics.get("components")
    if not isinstance(components, dict):
        return None
    value = components.get(component)
    if not isinstance(value, dict) or value.get("calculation_status") != "COMPLETE":
        return None
    return _finite(value.get(field))


def _spatial_components(candidate: dict[str, Any]) -> dict[str, float] | None:
    position = _metric(candidate, "position", "normalized_center_position_variance")
    spacing = _metric(candidate, "spacing", "normalized_gap_variance")
    width_cv = _metric(candidate, "dimensions", "width_coefficient_of_variation")
    height_cv = _metric(candidate, "dimensions", "height_coefficient_of_variation")
    area_cv = _metric(candidate, "dimensions", "area_coefficient_of_variation")
    coverage = _metric(candidate, "wall_coverage", "coverage_variance")
    required = (position, spacing, width_cv, height_cv, area_cv, coverage)
    if any(value is None for value in required):
        return None
    dimension = statistics.fmean((width_cv, height_cv, area_cv))
    return {
        "position": 100.0 * math.exp(-10.0 * position),
        "spacing": 100.0 * math.exp(-10.0 * spacing),
        "dimensions": 100.0 * math.exp(-dimension),
        "wall_coverage": 100.0 * math.exp(-10.0 * coverage),
    }


def _spatial_score(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    components = _spatial_components(candidate)
    if components is None:
        return None
    score = statistics.fmean(components.values())
    return score, components


def _collision_score(candidate: dict[str, Any]) -> float | None:
    severity = _metric(
        candidate,
        "collision_normalization",
        "collision_severity_index_diagnostic",
    )
    return 100.0 * (1.0 - min(1.0, max(0.0, severity))) if severity is not None else None


def _integrity_gate(candidate: dict[str, Any]) -> bool:
    metrics = candidate.get("candidate_quality_metrics")
    if not isinstance(metrics, dict):
        return False
    opening = metrics.get("opening_assignment")
    if not isinstance(opening, dict):
        return False
    return all(
        _finite(opening.get(field)) == 1.0
        for field in (
            "opening_geometry_completeness_ratio",
            "wall_assignment_coverage_ratio",
            "level_reference_coverage_ratio",
        )
    )


def _proposal_spatial(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    return _spatial_score(candidate)


def _proposal_collision(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    spatial = _spatial_score(candidate)
    collision = _collision_score(candidate)
    if spatial is None or collision is None:
        return None
    spatial_score, components = spatial
    components = {**components, "collision_diagnostic": collision}
    return spatial_score * 0.9 + collision * 0.1, components


def _proposal_integrity(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    return _spatial_score(candidate) if _integrity_gate(candidate) else None


PROPOSALS: dict[str, dict[str, Any]] = {
    "gate_spatial_geometry": {
        "scorer": _proposal_spatial,
        "max_points": 100,
        "gate": "VALID and all spatial components COMPLETE",
        "missing_handling": "NOT_SCORED",
        "partial_handling": "NOT_SCORED",
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "OUTSIDE_SCORE",
    },
    "gate_spatial_geometry_collision_diagnostic": {
        "scorer": _proposal_collision,
        "max_points": 100,
        "gate": "VALID and spatial/collision components COMPLETE",
        "missing_handling": "NOT_SCORED",
        "partial_handling": "NOT_SCORED",
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "10_PERCENT_DIAGNOSTIC_COMPONENT",
    },
    "gate_data_integrity_spatial_geometry": {
        "scorer": _proposal_integrity,
        "max_points": 100,
        "gate": "VALID, data-integrity ratios equal 1.0, spatial components COMPLETE",
        "missing_handling": "NOT_SCORED",
        "partial_handling": "NOT_SCORED",
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "WARNING_ONLY",
    },
}


def _selected(candidate: dict[str, Any], document: dict[str, Any]) -> bool:
    if isinstance(candidate.get("selected"), bool):
        return candidate["selected"]
    selected_path = document.get("selected_candidate")
    return isinstance(selected_path, str) and candidate.get("json_path") == selected_path


def _statistics(scores: list[float]) -> dict[str, Any]:
    return {
        "minimum": min(scores) if scores else None,
        "maximum": max(scores) if scores else None,
        "mean": statistics.fmean(scores) if scores else None,
        "median": statistics.median(scores) if scores else None,
        "population_standard_deviation": statistics.pstdev(scores) if scores else None,
        "unique_score_count": len(set(scores)),
        "score_100_rate": sum(score == 100 for score in scores) / len(scores) if scores else None,
    }


def simulate(documents: list[dict[str, Any]]) -> dict[str, Any]:
    results = {}
    for name, definition in PROPOSALS.items():
        scorer: Callable[[dict[str, Any]], tuple[float, dict] | None] = definition["scorer"]
        scores = []
        component_values: dict[str, list[float]] = {}
        comparable = ties = all_equal = selected_highest = selected_comparable = 0
        session_results = []
        for session_index, document in enumerate(documents, start=1):
            session_scores = []
            selected_score = None
            for candidate in document.get("candidates", []):
                if not isinstance(candidate, dict) or candidate.get("final_validation_status") != "VALID":
                    continue
                scored = scorer(candidate)
                if scored is None:
                    continue
                raw_score, components = scored
                score = round(max(0.0, min(100.0, raw_score)), 6)
                scores.append(score)
                session_scores.append(score)
                for component_name, value in components.items():
                    component_values.setdefault(component_name, []).append(value)
                if _selected(candidate, document):
                    selected_score = score
            if len(session_scores) >= 2:
                comparable += 1
                top = max(session_scores)
                top_count = sum(value == top for value in session_scores)
                ties += int(top_count > 1)
                all_equal += int(len(set(session_scores)) == 1)
                if selected_score is not None:
                    selected_comparable += 1
                    selected_highest += int(selected_score == top)
                session_results.append(
                    {
                        "session_index": session_index,
                        "candidate_count": len(session_scores),
                        "unique_score_count": len(set(session_scores)),
                        "top_score_tie": top_count > 1,
                        "all_candidates_equal": len(set(session_scores)) == 1,
                        "selected_highest_agreement": (
                            selected_score == top if selected_score is not None else None
                        ),
                    }
                )
        results[name] = {
            **{key: value for key, value in definition.items() if key != "scorer"},
            "formula": "documented deterministic exponential transforms; design-only",
            "score_status": "DESIGN_ONLY_NOT_SAVED",
            "candidate_count": len(scores),
            **_statistics(scores),
            "comparable_session_count": comparable,
            "top_score_tie_rate": ties / comparable if comparable else None,
            "all_candidates_equal_session_rate": all_equal / comparable if comparable else None,
            "difference_session_rate": (comparable - all_equal) / comparable if comparable else None,
            "selected_highest_agreement_rate": selected_highest / selected_comparable if selected_comparable else None,
            "component_variance": {
                component: statistics.pvariance(values) if values else None
                for component, values in sorted(component_values.items())
            },
            "sessions": session_results,
        }
    return {
        "design_only": True,
        "proposed_policy_version": PROPOSED_POLICY_VERSION,
        "not_for_selection": True,
        "not_for_ranking": True,
        "saved_scores_recalculated": False,
        "source_metric_schema_versions": {
            "candidate_quality_metrics_schema_version": "2.0",
            "candidate_differentiation_metrics_schema_version": "1.0",
            "opening_quality_metrics_schema_version": "1.0",
        },
        "proposals": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run design-only Policy 3 differentiation trials."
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
        if isinstance(payload := json.loads(path.read_text(encoding="utf-8")), dict)
    ]
    report = simulate(documents)
    rendered = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
