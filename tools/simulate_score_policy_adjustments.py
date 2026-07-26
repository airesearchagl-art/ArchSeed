from __future__ import annotations

import argparse
import glob
import json
import math
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


POLICY_IDS = (
    "A_CONTINUOUS_WEIGHTED",
    "B_GATE_CONTINUOUS",
    "C_NEUTRAL_BASELINE",
)
POLICY_METADATA = {
    "A_CONTINUOUS_WEIGHTED": {
        "proposed_score_version": "2.1",
        "proposed_breakdown_schema_version": "3",
    },
    "B_GATE_CONTINUOUS": {
        "proposed_score_version": "3.0",
        "proposed_breakdown_schema_version": "3",
    },
    "C_NEUTRAL_BASELINE": {
        "proposed_score_version": "3.0",
        "proposed_breakdown_schema_version": "3",
    },
}

FIXTURES = (
    {
        "name": "standard",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.20,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "aspect_moderately_extreme",
        "metrics": {
            "aspect_ratio": 2.5,
            "opening_to_wall_area_ratio": 0.20,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "aspect_very_extreme",
        "metrics": {
            "aspect_ratio": 5.5,
            "opening_to_wall_area_ratio": 0.20,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "opening_ratio_low",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.005,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "opening_ratio_high",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.75,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "door_only",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.10,
            "has_door": True,
            "has_window": False,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "window_only",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.10,
            "has_door": False,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "no_openings",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.0,
            "has_door": False,
            "has_window": False,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "repaired",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": 0.20,
            "has_door": True,
            "has_window": True,
            "repaired": True,
        },
        "validation_status": "VALID",
        "metrics_status": "COMPLETE",
        "repair_status": "SUCCEEDED",
    },
    {
        "name": "partial",
        "metrics": {
            "aspect_ratio": 1.5,
            "opening_to_wall_area_ratio": None,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "PARTIAL",
        "repair_status": "NOT_NEEDED",
    },
    {
        "name": "invalid",
        "metrics": None,
        "validation_status": "INVALID",
        "metrics_status": "NOT_CALCULATED",
        "repair_status": "NOT_APPLICABLE",
    },
    {
        "name": "metric_missing",
        "metrics": {
            "aspect_ratio": None,
            "opening_to_wall_area_ratio": 0.20,
            "has_door": True,
            "has_window": True,
            "repaired": False,
        },
        "validation_status": "VALID",
        "metrics_status": "PARTIAL",
        "repair_status": "NOT_NEEDED",
    },
)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _round_score(value: float) -> float:
    return round(value, 4)


def _aspect_continuous(value: float | None, max_points: float) -> float:
    if value is None or value < 1:
        return 0.0
    return max_points * _clamp((5.0 - value) / 4.0, 0.0, 1.0)


def _opening_continuous(value: float | None, max_points: float) -> float:
    if value is None or value < 0:
        return 0.0
    return max_points * _clamp(1.0 - abs(value - 0.20) / 0.20, 0.0, 1.0)


def _opening_presence_points(metrics: dict[str, Any], max_points: float) -> float:
    has_door = metrics.get("has_door")
    has_window = metrics.get("has_window")
    if not isinstance(has_door, bool) or not isinstance(has_window, bool):
        return 0.0
    return max_points * (int(has_door) + int(has_window)) / 2.0


def _result(
    policy_id: str,
    status: str,
    breakdown: dict[str, dict[str, Any]],
    warnings: list[str],
) -> dict[str, Any]:
    if status == "NOT_CALCULATED":
        raw_score = score = None
    else:
        raw_score = sum(float(item["points"]) for item in breakdown.values())
        score = _clamp(raw_score, 0.0, 100.0)
    return {
        "simulation_only": True,
        "policy_id": policy_id,
        **POLICY_METADATA[policy_id],
        "score": _round_score(score) if score is not None else None,
        "raw_score": (
            _round_score(raw_score) if raw_score is not None else None
        ),
        "status": status,
        "breakdown": breakdown,
        "warnings": warnings,
    }


def _not_calculated(policy_id: str, reason: str) -> dict[str, Any]:
    return _result(policy_id, "NOT_CALCULATED", {}, [reason])


def simulate_continuous_weighted(
    metrics: dict[str, Any] | None,
    validation_status: str,
    metrics_status: str,
    repair_status: str,
) -> dict[str, Any]:
    policy_id = POLICY_IDS[0]
    if validation_status != "VALID":
        return _not_calculated(policy_id, "Candidate is not VALID.")
    if not isinstance(metrics, dict) or metrics_status == "NOT_CALCULATED":
        return _not_calculated(policy_id, "Quality metrics are unavailable.")

    warnings: list[str] = []
    status = "COMPLETE" if metrics_status == "COMPLETE" else "PARTIAL"
    if status == "PARTIAL":
        warnings.append("Missing components are zero and are not re-normalized.")

    repaired = metrics.get("repaired")
    if not isinstance(repaired, bool):
        repaired = repair_status == "SUCCEEDED" if repair_status in (
            "SUCCEEDED",
            "NOT_NEEDED",
        ) else None
    repair_points = 15.0 if repaired is False else 5.0 if repaired is True else 0.0
    if repaired is None:
        warnings.append("Repair status is unknown; repair points are zero.")

    aspect = _number(metrics.get("aspect_ratio"))
    opening_ratio = _number(metrics.get("opening_to_wall_area_ratio"))
    breakdown = {
        "structural_validity": {
            "points": 30.0,
            "max_points": 30.0,
            "role": "VALID observation",
        },
        "metrics_completeness": {
            "points": 20.0 if metrics_status == "COMPLETE" else 5.0,
            "max_points": 20.0,
            "role": "metrics status",
        },
        "repair_stability": {
            "points": repair_points,
            "max_points": 15.0,
            "role": "known repair outcome",
        },
        "opening_completeness": {
            "points": _opening_presence_points(metrics, 15.0),
            "max_points": 15.0,
            "role": "door/window observations",
        },
        "geometry_plausibility": {
            "points": _aspect_continuous(aspect, 10.0)
            + _opening_continuous(opening_ratio, 10.0),
            "max_points": 20.0,
            "role": "continuous aspect and opening ratios",
        },
    }
    return _result(policy_id, status, breakdown, warnings)


def simulate_gate_continuous(
    metrics: dict[str, Any] | None,
    validation_status: str,
    metrics_status: str,
    repair_status: str,
) -> dict[str, Any]:
    policy_id = POLICY_IDS[1]
    if validation_status != "VALID":
        return _not_calculated(policy_id, "VALID gate failed.")
    if not isinstance(metrics, dict) or metrics_status == "NOT_CALCULATED":
        return _not_calculated(policy_id, "Metrics availability gate failed.")

    warnings: list[str] = []
    status = "COMPLETE" if metrics_status == "COMPLETE" else "PARTIAL"
    if status == "PARTIAL":
        warnings.append("Missing geometry components are zero and not re-normalized.")
    if repair_status == "SUCCEEDED":
        warnings.append("Repair is recorded but not scored by this proposal.")
    if metrics.get("has_door") is not True or metrics.get("has_window") is not True:
        warnings.append(
            "Opening presence is observational metadata, not a score component."
        )

    aspect = _number(metrics.get("aspect_ratio"))
    opening_ratio = _number(metrics.get("opening_to_wall_area_ratio"))
    breakdown = {
        "aspect_non_extremeness": {
            "points": _aspect_continuous(aspect, 50.0),
            "max_points": 50.0,
            "role": "continuous rectangular aspect observation",
        },
        "opening_ratio_non_extremeness": {
            "points": _opening_continuous(opening_ratio, 50.0),
            "max_points": 50.0,
            "role": "continuous nominal opening ratio observation",
        },
    }
    return _result(policy_id, status, breakdown, warnings)


def _aspect_penalty(value: float | None) -> float:
    if value is None or value < 1:
        return -20.0
    if value <= 2:
        return 0.0
    return -20.0 * _clamp((value - 2.0) / 3.0, 0.0, 1.0)


def _opening_penalty(value: float | None) -> float:
    if value is None or value < 0:
        return -10.0
    if value < 0.02:
        return -10.0 * _clamp((0.02 - value) / 0.02, 0.0, 1.0)
    if value <= 0.60:
        return 0.0
    return -10.0 * _clamp((value - 0.60) / 0.40, 0.0, 1.0)


def simulate_neutral_baseline(
    metrics: dict[str, Any] | None,
    validation_status: str,
    metrics_status: str,
    repair_status: str,
) -> dict[str, Any]:
    policy_id = POLICY_IDS[2]
    if validation_status != "VALID":
        return _not_calculated(policy_id, "Candidate is not VALID.")
    if not isinstance(metrics, dict) or metrics_status == "NOT_CALCULATED":
        return _not_calculated(policy_id, "Quality metrics are unavailable.")

    warnings: list[str] = []
    status = "COMPLETE" if metrics_status == "COMPLETE" else "PARTIAL"
    if status == "PARTIAL":
        warnings.append("PARTIAL status receives a visible fixed deduction.")
    repair_penalty = -5.0 if repair_status == "SUCCEEDED" else 0.0
    if repair_status not in ("SUCCEEDED", "NOT_NEEDED"):
        warnings.append("Unknown repair severity was not inferred.")

    breakdown = {
        "neutral_baseline": {
            "points": 70.0,
            "max_points": 70.0,
            "role": "neutral starting point",
        },
        "aspect_penalty": {
            "points": _aspect_penalty(_number(metrics.get("aspect_ratio"))),
            "max_points": 0.0,
            "role": "deduction for missing or extreme aspect ratio",
        },
        "opening_ratio_penalty": {
            "points": _opening_penalty(
                _number(metrics.get("opening_to_wall_area_ratio"))
            ),
            "max_points": 0.0,
            "role": "deduction for missing or extreme opening ratio",
        },
        "repair_penalty": {
            "points": repair_penalty,
            "max_points": 0.0,
            "role": "known repair event only",
        },
        "partial_penalty": {
            "points": -10.0 if status == "PARTIAL" else 0.0,
            "max_points": 0.0,
            "role": "explicit incomplete-metrics deduction",
        },
    }
    return _result(policy_id, status, breakdown, warnings)


SIMULATORS = {
    POLICY_IDS[0]: simulate_continuous_weighted,
    POLICY_IDS[1]: simulate_gate_continuous,
    POLICY_IDS[2]: simulate_neutral_baseline,
}


def simulate_record(policy_id: str, record: dict[str, Any]) -> dict[str, Any]:
    return SIMULATORS[policy_id](
        record.get("metrics"),
        str(record.get("validation_status", "INVALID")),
        str(record.get("metrics_status", "NOT_CALCULATED")),
        str(record.get("repair_status", "NOT_APPLICABLE")),
    )


def fixture_results() -> dict[str, list[dict[str, Any]]]:
    return {
        policy_id: [
            {
                "fixture": fixture["name"],
                **simulate_record(policy_id, fixture),
            }
            for fixture in FIXTURES
        ]
        for policy_id in POLICY_IDS
    }


def load_saved_sessions(patterns: Iterable[str]) -> list[dict[str, Any]]:
    paths: list[Path] = []
    for pattern in patterns:
        matches = [Path(path) for path in sorted(glob.glob(pattern))]
        paths.extend(matches or [Path(pattern)])

    sessions = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(
            payload.get("candidates"), list
        ):
            raise ValueError(f"{path.name} does not contain candidate records.")
        records = []
        for candidate in payload["candidates"]:
            if not isinstance(candidate, dict):
                continue
            records.append(
                {
                    "candidate_index": candidate.get("candidate_index"),
                    "metrics": candidate.get("quality_metrics"),
                    "validation_status": candidate.get(
                        "final_validation_status", "INVALID"
                    ),
                    "metrics_status": candidate.get(
                        "quality_metrics_status", "NOT_CALCULATED"
                    ),
                    "repair_status": candidate.get(
                        "repair_status", "NOT_APPLICABLE"
                    ),
                }
            )
        sessions.append({"source": path.name, "records": records})
    return sessions


def _distribution(scores: list[float]) -> dict[str, Any]:
    if not scores:
        return {
            "count": 0,
            "minimum": None,
            "maximum": None,
            "mean": None,
            "median": None,
            "standard_deviation": None,
            "unique_score_count": 0,
            "score_100_rate": None,
        }
    return {
        "count": len(scores),
        "minimum": min(scores),
        "maximum": max(scores),
        "mean": statistics.fmean(scores),
        "median": statistics.median(scores),
        "standard_deviation": statistics.pstdev(scores),
        "unique_score_count": len(set(scores)),
        "score_100_rate": scores.count(100.0) / len(scores),
    }


def summarize_saved_sessions(
    policy_id: str,
    sessions: list[dict[str, Any]],
) -> dict[str, Any]:
    simulated_sessions = []
    all_results = []
    for session in sessions:
        results = [
            {
                "candidate_index": record["candidate_index"],
                **simulate_record(policy_id, record),
            }
            for record in session["records"]
        ]
        all_results.extend(results)
        scores = [
            float(result["score"])
            for result in results
            if result["score"] is not None
        ]
        simulated_sessions.append(
            {
                "source": session["source"],
                "results": results,
                "top_score_tie": (
                    len(scores) > 1 and scores.count(max(scores)) > 1
                ),
                "all_scores_equal": (
                    len(scores) > 1 and len(set(scores)) == 1
                ),
            }
        )

    scores = [
        float(result["score"])
        for result in all_results
        if result["score"] is not None
    ]
    component_points: dict[str, list[float]] = {}
    for result in all_results:
        for name, component in result["breakdown"].items():
            component_points.setdefault(name, []).append(
                float(component["points"])
            )
    component_variance = {
        name: statistics.pvariance(points)
        for name, points in sorted(component_points.items())
    }
    comparable_sessions = [
        session
        for session in simulated_sessions
        if len(session["results"]) > 1
    ]
    return {
        "simulation_only": True,
        "policy_id": policy_id,
        "session_count": len(simulated_sessions),
        "candidate_count": len(all_results),
        "distribution": _distribution(scores),
        "top_score_tie_rate": (
            sum(session["top_score_tie"] for session in comparable_sessions)
            / len(comparable_sessions)
            if comparable_sessions
            else None
        ),
        "all_candidates_equal_session_rate": (
            sum(
                session["all_scores_equal"]
                for session in comparable_sessions
            )
            / len(comparable_sessions)
            if comparable_sessions
            else None
        ),
        "component_variance": component_variance,
        "sessions": simulated_sessions,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Design-only offline simulation for Score Policy adjustment proposals."
        )
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Saved Candidate Session JSON path or glob. May be repeated.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional simulation JSON output. Never rewrites input sessions.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload: dict[str, Any] = {
        "simulation_only": True,
        "fixture_results": fixture_results(),
    }
    if args.input:
        sessions = load_saved_sessions(args.input)
        payload["saved_session_results"] = {
            policy_id: summarize_saved_sessions(policy_id, sessions)
            for policy_id in POLICY_IDS
        }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
