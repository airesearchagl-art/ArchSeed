from __future__ import annotations

import argparse
import glob
import json
import math
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any

try:
    from tools.generation_condition_analysis import generation_condition_id
except ModuleNotFoundError:
    from generation_condition_analysis import generation_condition_id


PROPOSED_POLICY_VERSION = "3.0-draft"


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _metric(
    candidate: dict[str, Any],
    component: str,
    field: str,
    *,
    require_complete_metrics: bool = False,
) -> float | None:
    metrics = candidate.get("candidate_differentiation_metrics")
    if not isinstance(metrics, dict) or (
        require_complete_metrics
        and metrics.get("calculation_status") != "COMPLETE"
    ):
        return None
    components = metrics.get("components")
    if not isinstance(components, dict):
        return None
    value = components.get(component)
    if not isinstance(value, dict) or value.get("calculation_status") != "COMPLETE":
        return None
    return _finite(value.get(field))


def _spatial_components(
    candidate: dict[str, Any],
    *,
    include_dimensions: bool,
    require_complete_metrics: bool,
) -> dict[str, float] | None:
    position = _metric(
        candidate,
        "position",
        "normalized_center_position_variance",
        require_complete_metrics=require_complete_metrics,
    )
    spacing = _metric(
        candidate,
        "spacing",
        "normalized_gap_variance",
        require_complete_metrics=require_complete_metrics,
    )
    required: tuple[float | None, ...] = (position, spacing)
    dimensions: list[float] = []
    if include_dimensions:
        dimension_values = [
            _metric(
                candidate,
                "dimensions",
                field,
                require_complete_metrics=require_complete_metrics,
            )
            for field in (
                "width_coefficient_of_variation",
                "height_coefficient_of_variation",
                "area_coefficient_of_variation",
            )
        ]
        required = (*required, *dimension_values)
        dimensions = [value for value in dimension_values if value is not None]
    if any(value is None for value in required):
        return None
    components = {
        "position": 100.0 * math.exp(-10.0 * position),
        "spacing": 100.0 * math.exp(-10.0 * spacing),
    }
    if include_dimensions:
        components["dimensions"] = 100.0 * math.exp(-statistics.fmean(dimensions))
    return components


def _spatial_score(
    candidate: dict[str, Any],
    *,
    include_dimensions: bool,
    require_complete_metrics: bool,
) -> tuple[float, dict] | None:
    components = _spatial_components(
        candidate,
        include_dimensions=include_dimensions,
        require_complete_metrics=require_complete_metrics,
    )
    if components is None:
        return None
    score = statistics.fmean(components.values())
    return score, components


def _proposal_minimal(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    return _spatial_score(
        candidate, include_dimensions=False, require_complete_metrics=False
    )


def _proposal_spatial_dimensions(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    return _spatial_score(
        candidate, include_dimensions=True, require_complete_metrics=False
    )


def _proposal_conservative(candidate: dict[str, Any]) -> tuple[float, dict] | None:
    return _spatial_score(
        candidate, include_dimensions=False, require_complete_metrics=True
    )


PROPOSALS: dict[str, dict[str, Any]] = {
    "A_minimal_spatial": {
        "scorer": _proposal_minimal,
        "max_points": 100,
        "gate": "VALID and required position/spacing Metrics calculable",
        "missing_handling": "NOT_SCORED",
        "partial_handling": "NOT_SCORED",
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "WARNING_ONLY",
    },
    "B_spatial_plus_dimensions": {
        "scorer": _proposal_spatial_dimensions,
        "max_points": 100,
        "gate": "VALID and required position/spacing/dimension Metrics calculable",
        "missing_handling": "NOT_SCORED",
        "partial_handling": "NOT_SCORED",
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "WARNING_ONLY",
    },
    "C_conservative_gate_spatial": {
        "scorer": _proposal_conservative,
        "max_points": 100,
        "gate": "VALID and differentiation Metrics COMPLETE with position/spacing calculable",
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


def _grouped_statistics(session_results: list[dict[str, Any]], field: str) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for session in session_results:
        grouped.setdefault(session[field], []).append(session)
    output = {}
    for key, sessions in sorted(grouped.items()):
        scores = [score for session in sessions for score in session["scores"]]
        comparable = [session for session in sessions if len(session["scores"]) >= 2]
        all_equal = sum(session["all_candidates_equal"] for session in comparable)
        ties = sum(session["top_score_tie"] for session in comparable)
        output[key] = {
            "session_count": len(sessions),
            "candidate_count": len(scores),
            **_statistics(scores),
            "comparable_session_count": len(comparable),
            "top_score_tie_rate": ties / len(comparable) if comparable else None,
            "all_candidates_equal_session_rate": all_equal / len(comparable) if comparable else None,
            "difference_session_rate": (len(comparable) - all_equal) / len(comparable) if comparable else None,
        }
    return output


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
            else:
                top = max(session_scores) if session_scores else None
                top_count = 1 if session_scores else 0
            session_results.append(
                {
                    "session_index": session_index,
                    "model_id": document.get("model_id", "unreported"),
                    "prompt_id": document.get("prompt_id", "unreported"),
                    "generation_condition_id": generation_condition_id(
                        document.get("generation_metadata")
                    ),
                    "candidate_count": len(session_scores),
                    "scores": session_scores,
                    "unique_score_count": len(set(session_scores)),
                    "top_score_tie": top_count > 1 if len(session_scores) >= 2 else None,
                    "all_candidates_equal": (
                        len(set(session_scores)) == 1 if len(session_scores) >= 2 else None
                    ),
                    "selected_highest_agreement": (
                        selected_score == top
                        if selected_score is not None and top is not None
                        else None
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
            "by_generation_condition": _grouped_statistics(
                session_results, "generation_condition_id"
            ),
            "by_model": _grouped_statistics(session_results, "model_id"),
            "by_prompt": _grouped_statistics(session_results, "prompt_id"),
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
