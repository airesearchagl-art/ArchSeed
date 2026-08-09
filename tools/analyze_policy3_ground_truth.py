from __future__ import annotations

import argparse
import glob
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from tools.generate_with_lmstudio import utc_now, write_json
    from tools.policy3_quality_fixtures import (
        build_manipulation_fixtures,
        evaluate_candidate,
        evaluate_pathological_fixtures,
    )
    from tools.policy3_quality_ground_truth import LABELS
    from tools.policy3_score_analysis import score_distribution
except ModuleNotFoundError:
    from generate_with_lmstudio import utc_now, write_json
    from policy3_quality_fixtures import (
        build_manipulation_fixtures,
        evaluate_candidate,
        evaluate_pathological_fixtures,
    )
    from policy3_quality_ground_truth import LABELS
    from policy3_score_analysis import score_distribution


ANALYSIS_VERSION = "0.10"
LABEL_RANK = {"REJECT": 0, "REVIEW": 1, "ACCEPT": 2}
PATHOLOGY_REASONS = {
    "DUPLICATE_OPENINGS",
    "OVERLAPPING_OPENINGS",
    "OUT_OF_BOUNDS_OPENING",
    "INCOMPLETE_REQUIRED_GEOMETRY",
    "UNRESOLVED_WALL_REFERENCE",
    "UNRESOLVED_LEVEL_REFERENCE",
    "INTERNAL_INCONSISTENCY",
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _label(record: dict[str, Any]) -> str | None:
    ground_truth = record.get("ground_truth")
    value = ground_truth.get("label") if isinstance(ground_truth, dict) else None
    return value if value in LABEL_RANK else None


def _score(record: dict[str, Any]) -> float | None:
    return _finite(record.get("v3_score"))


def _distribution_by_label(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        label: score_distribution(
            [
                score
                for record in records
                if _label(record) == label
                and (score := _score(record)) is not None
            ]
        )
        for label in LABELS
    }


def _pairwise(records: list[dict[str, Any]]) -> dict[str, Any]:
    pairs: dict[str, dict[str, int]] = {}
    totals = Counter()
    comparable = [
        record
        for record in records
        if _label(record) is not None and _score(record) is not None
    ]
    for left_index, left in enumerate(comparable):
        for right in comparable[left_index + 1 :]:
            left_label = _label(left)
            right_label = _label(right)
            if left_label == right_label:
                continue
            assert left_label is not None and right_label is not None
            higher, lower = (
                (left, right)
                if LABEL_RANK[left_label] > LABEL_RANK[right_label]
                else (right, left)
            )
            higher_label = _label(higher)
            lower_label = _label(lower)
            key = f"{higher_label}_OVER_{lower_label}"
            bucket = pairs.setdefault(
                key, {"comparable_pair_count": 0, "agreement_count": 0, "disagreement_count": 0, "tie_count": 0}
            )
            bucket["comparable_pair_count"] += 1
            totals["comparable_pair_count"] += 1
            higher_score = _score(higher)
            lower_score = _score(lower)
            assert higher_score is not None and lower_score is not None
            if higher_score > lower_score:
                outcome = "agreement_count"
            elif higher_score < lower_score:
                outcome = "disagreement_count"
            else:
                outcome = "tie_count"
            bucket[outcome] += 1
            totals[outcome] += 1

    def with_rates(bucket: dict[str, int]) -> dict[str, Any]:
        denominator = bucket["comparable_pair_count"]
        return {
            **bucket,
            "agreement_rate": bucket["agreement_count"] / denominator if denominator else None,
            "disagreement_rate": bucket["disagreement_count"] / denominator if denominator else None,
            "tie_rate": bucket["tie_count"] / denominator if denominator else None,
        }

    return {
        **with_rates(
            {
                "comparable_pair_count": totals["comparable_pair_count"],
                "agreement_count": totals["agreement_count"],
                "disagreement_count": totals["disagreement_count"],
                "tie_count": totals["tie_count"],
            }
        ),
        "by_label_pair": {key: with_rates(value) for key, value in sorted(pairs.items())},
        "ordinal_label_diagnostic_only": True,
        "production_ranking_created": False,
    }


def _accept_reject_overlap(records: list[dict[str, Any]]) -> dict[str, Any]:
    accept_records = [record for record in records if _label(record) == "ACCEPT" and _score(record) is not None]
    reject_records = [record for record in records if _label(record) == "REJECT" and _score(record) is not None]
    accept = [_score(record) for record in accept_records]
    reject = [_score(record) for record in reject_records]
    assert all(score is not None for score in accept + reject)
    accept_values = [float(score) for score in accept if score is not None]
    reject_values = [float(score) for score in reject if score is not None]
    overlap_min = max(min(accept_values), min(reject_values)) if accept_values and reject_values else None
    overlap_max = min(max(accept_values), max(reject_values)) if accept_values and reject_values else None
    overlaps = bool(
        overlap_min is not None and overlap_max is not None and overlap_min <= overlap_max
    )
    return {
        "accept_count": len(accept_values),
        "reject_count": len(reject_values),
        "accept_range": [min(accept_values), max(accept_values)] if accept_values else None,
        "reject_range": [min(reject_values), max(reject_values)] if reject_values else None,
        "ranges_overlap": overlaps,
        "overlap_interval": [overlap_min, overlap_max] if overlaps else None,
        "false_positive_style_reject_count": (
            sum(float(_score(record)) >= min(accept_values) for record in reject_records)
            if accept_values
            else 0
        ),
        "false_negative_style_accept_count": (
            sum(float(_score(record)) <= max(reject_values) for record in accept_records)
            if reject_values
            else 0
        ),
        "style_case_definition": (
            "Relative range overlap only: REJECT at/above minimum ACCEPT and "
            "ACCEPT at/below maximum REJECT; not classification errors or a threshold."
        ),
        "production_threshold_selected": False,
    }


def _pathological_high_scores(records: list[dict[str, Any]]) -> dict[str, Any]:
    accept_scores = [score for record in records if _label(record) == "ACCEPT" and (score := _score(record)) is not None]
    accept_max = max(accept_scores) if accept_scores else None
    pathological = []
    for record in records:
        ground_truth = record.get("ground_truth")
        reasons = ground_truth.get("reason_codes", []) if isinstance(ground_truth, dict) else []
        score = _score(record)
        if (
            _label(record) == "REJECT"
            and score is not None
            and PATHOLOGY_REASONS.intersection(reasons)
            and accept_max is not None
            and score >= accept_max
        ):
            pathological.append(
                {
                    "candidate_reference": record.get("candidate_reference"),
                    "score": score,
                    "reason_codes": reasons,
                    "diagnostic_codes": [
                        "SHADOW_SCORE_PATHOLOGICAL_REWARD",
                        "SHADOW_SCORE_LABEL_DISAGREEMENT",
                    ],
                }
            )
    return {
        "definition": "REJECT pathology with v3 score at or above the maximum scored ACCEPT candidate",
        "accept_reference_maximum": accept_max,
        "count": len(pathological),
        "records": pathological,
        "fixed_score_threshold_used": False,
        "production_warning_added": False,
    }


def _group_summary(records: list[dict[str, Any]], field: str) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        value = record.get(field)
        key = value if isinstance(value, str) and value else "unreported"
        grouped.setdefault(key, []).append(record)
    return {
        key: {
            "candidate_count": len(values),
            "label_distribution": dict(sorted(Counter(_label(value) or "UNLABELED" for value in values).items())),
            "score_by_label": _distribution_by_label(values),
        }
        for key, values in sorted(grouped.items())
    }


def analyze_manipulations(cases: list[dict[str, Any]]) -> dict[str, Any]:
    results = []
    inversions = []
    for case in cases:
        name = case["case_name"]
        before = evaluate_candidate(case["before"], candidate_reference=f"manipulation:{name}:before")
        after = evaluate_candidate(case["after"], candidate_reference=f"manipulation:{name}:after")
        before_score = _score(before)
        after_score = _score(after)
        before_label = _label(before)
        after_label = _label(after)
        delta = after_score - before_score if before_score is not None and after_score is not None else None
        worsened = (
            before_label in LABEL_RANK
            and after_label in LABEL_RANK
            and LABEL_RANK[after_label] < LABEL_RANK[before_label]
        )
        inversion = bool(worsened and delta is not None and delta > 0)
        diagnostic_codes = []
        if inversion:
            diagnostic_codes = [
                "SHADOW_SCORE_QUALITY_INVERSION",
                "SHADOW_SCORE_LABEL_DISAGREEMENT",
            ]
            if after_label == "REJECT":
                diagnostic_codes.append("SHADOW_SCORE_PATHOLOGICAL_REWARD")
        result = {
            "case_name": name,
            "before_score": before_score,
            "after_score": after_score,
            "score_delta": delta,
            "ground_truth_before": before_label,
            "ground_truth_after": after_label,
            "quality_worsened": worsened,
            "quality_inversion": inversion,
            "diagnostic_codes": diagnostic_codes,
            "before_warnings": before["opening_warning_codes"],
            "after_warnings": after["opening_warning_codes"],
            "before_gate": before["v3_score_gate"],
            "after_gate": after["v3_score_gate"],
        }
        results.append(result)
        if inversion:
            inversions.append(result)
    return {
        "case_count": len(results),
        "quality_inversion_count": len(inversions),
        "cases": results,
        "inversions": inversions,
        "production_score_or_warning_changed": False,
    }


def analyze_labeled_records(
    records: list[dict[str, Any]],
    *,
    manipulation_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    label_counts = Counter(_label(record) or "UNLABELED" for record in records)
    source_counts = Counter()
    reviewer_counts = Counter()
    for record in records:
        ground_truth = record.get("ground_truth")
        if isinstance(ground_truth, dict):
            source_counts[str(ground_truth.get("source", "unreported"))] += 1
            reviewer_counts[str(ground_truth.get("reviewer_type", "unreported"))] += 1
    return {
        "candidate_count": len(records),
        "labeled_candidate_count": sum(label_counts[label] for label in LABELS),
        "quality_ground_truth_distribution": dict(sorted(label_counts.items())),
        "label_source_distribution": dict(sorted(source_counts.items())),
        "reviewer_type_distribution": dict(sorted(reviewer_counts.items())),
        "human_reviewed_candidate_count": reviewer_counts["human"],
        "score_by_ground_truth_label": _distribution_by_label(records),
        "pairwise_label_score_agreement": _pairwise(records),
        "pathological_high_score_analysis": _pathological_high_scores(records),
        "accept_reject_score_overlap": _accept_reject_overlap(records),
        "unresolved_review_count": label_counts["REVIEW"],
        "score_by_model_and_label": _group_summary(records, "model_id"),
        "score_by_prompt_and_label": _group_summary(records, "prompt_id"),
        "score_by_generation_condition_and_label": _group_summary(records, "generation_condition_id"),
        "manipulation_analysis": manipulation_analysis or {
            "case_count": 0,
            "quality_inversion_count": 0,
            "cases": [],
            "inversions": [],
        },
        "production_threshold_selected": False,
        "selection_connected": False,
        "ranking_implemented": False,
    }


def _geometry_summary(candidate: dict[str, Any]) -> dict[str, Any]:
    building = candidate.get("building") if isinstance(candidate, dict) else None
    if not isinstance(building, dict):
        return {"available": False}
    footprint = building.get("footprint")
    levels = building.get("levels")
    openings = building.get("openings")
    opening_types = Counter(
        str(item.get("type", "unknown"))
        for item in openings
        if isinstance(item, dict)
    ) if isinstance(openings, list) else Counter()
    return {
        "available": True,
        "footprint_mm": footprint if isinstance(footprint, dict) else None,
        "level_count": len(levels) if isinstance(levels, list) else None,
        "opening_count": len(openings) if isinstance(openings, list) else None,
        "opening_type_distribution": dict(sorted(opening_types.items())),
    }


def _opening_summary(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    building = candidate.get("building") if isinstance(candidate, dict) else None
    openings = building.get("openings") if isinstance(building, dict) else None
    if not isinstance(openings, list):
        return []
    fields = (
        "level",
        "wall",
        "type",
        "width_mm",
        "height_mm",
        "sill_height_mm",
        "offset_mm",
    )
    return [
        {field: opening.get(field) for field in fields}
        for opening in openings
        if isinstance(opening, dict)
    ]


def build_blind_review_pack(records: list[dict[str, Any]], *, limit: int = 25) -> dict[str, Any]:
    items = []
    for index, record in enumerate(
        sorted(records, key=lambda value: str(value.get("candidate_reference")))[:limit],
        start=1,
    ):
        candidate = record.get("candidate")
        candidate = candidate if isinstance(candidate, dict) else {}
        items.append(
            {
                "blind_review_id": f"blind_{index:03d}",
                "candidate_reference": record.get("candidate_reference"),
                "geometry_summary": _geometry_summary(candidate),
                "opening_summary": _opening_summary(candidate),
                "non_score_warnings": record.get("opening_warning_codes", []),
                "review_input": {
                    "label": None,
                    "reason_codes": [],
                    "confidence": None,
                    "notes": "",
                },
                "score_hidden": True,
            }
        )
    return {
        "blind_review_pack_schema_version": "1.0",
        "candidate_count": len(items),
        "blind_to_v3_score": True,
        "score_hidden": True,
        "model_hidden": True,
        "generation_condition_hidden": True,
        "prior_label_hidden": True,
        "human_review_performed": False,
        "instructions": (
            "Assign ACCEPT, REVIEW, or REJECT from geometry only. Do not consult "
            "Score, model, generation condition, selection, or prior labels."
        ),
        "items": items,
    }


def _session_paths(patterns: list[str]) -> list[Path]:
    paths = set()
    for pattern in patterns:
        for match in glob.glob(pattern, recursive=True):
            path = Path(match)
            if not any(part.startswith("pytest-") for part in path.parts):
                paths.add(path)
    return sorted(paths, key=lambda path: path.as_posix())


def load_saved_valid_candidates(
    paths: list[Path], *, created_at: str
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    records = []
    failures = []
    seen_paths: set[str] = set()
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            candidates = payload.get("candidates")
            if not isinstance(candidates, list):
                raise ValueError("Session has no candidates array.")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures.append({"source_file": path.as_posix(), "error": str(exc)})
            continue
        metadata = payload.get("generation_metadata")
        generation_settings = payload.get("generation_settings")
        condition = None
        if isinstance(metadata, dict):
            condition = metadata.get("generation_condition_id")
        if condition is None and isinstance(generation_settings, dict):
            condition = generation_settings.get("generation_condition_id")
        for raw in candidates:
            if not isinstance(raw, dict) or raw.get("final_validation_status") != "VALID":
                continue
            json_path = raw.get("json_path")
            if not isinstance(json_path, str) or not json_path or json_path in seen_paths:
                continue
            candidate_path = Path(json_path)
            try:
                candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                failures.append({"source_file": json_path, "error": str(exc)})
                continue
            seen_paths.add(json_path)
            result = evaluate_candidate(
                candidate,
                candidate_reference=json_path,
                source="offline_saved_candidate",
                created_at=created_at,
            )
            result.update(
                {
                    "candidate": candidate,
                    "source_session": path.as_posix(),
                    "model_id": payload.get("model_id", "unreported"),
                    "prompt_id": payload.get("prompt_id", "unreported"),
                    "generation_condition_id": condition or "unreported",
                }
            )
            records.append(result)
    return records, failures


def build_report(paths: list[Path], *, generated_at: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    timestamp = generated_at or utc_now()
    fixtures = evaluate_pathological_fixtures()
    manipulations = analyze_manipulations(build_manipulation_fixtures())
    saved, failures = load_saved_valid_candidates(paths, created_at=timestamp)
    fixture_analysis = analyze_labeled_records(fixtures, manipulation_analysis=manipulations)
    broader_analysis = analyze_labeled_records(saved)
    combined_analysis = analyze_labeled_records(fixtures + saved, manipulation_analysis=manipulations)
    decision = "B_REDESIGN_REQUIRED"
    return (
        {
            "analysis_version": ANALYSIS_VERSION,
            "generated_at": timestamp,
            "offline_only": True,
            "source_json_rewritten": False,
            "quality_ground_truth_schema_version": "1.0",
            "human_review_performed": False,
            "input_session_count": len(paths),
            "load_failures": failures,
            "fixture_results": fixtures,
            "fixture_analysis": fixture_analysis,
            "broader_valid_dataset_analysis": broader_analysis,
            "combined_analysis": combined_analysis,
            "policy3_validation_decision": decision,
            "production_repromotion_ready": False,
            "selection_readiness": "NOT_READY_SCORE_REDESIGN_AND_REVALIDATION_REQUIRED",
            "ranking_decision": "DEFERRED_NOT_IMPLEMENTED",
            "interpretation_boundaries": {
                "quality_correctness_validated": False,
                "production_threshold_selected": False,
                "production_score_changed": False,
                "selection_connected": False,
                "ranking_implemented": False,
            },
        },
        build_blind_review_pack(saved),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline independent validation of Policy 3 shadow Score.")
    parser.add_argument("inputs", nargs="+", help="Saved candidate session paths/globs.")
    parser.add_argument("--output", type=Path, required=True, help="Ignored Analysis 0.10 JSON path.")
    parser.add_argument("--review-pack", type=Path, required=True, help="Ignored blind review-pack JSON path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = _session_paths(args.inputs)
    if not paths:
        raise SystemExit("No candidate session files matched.")
    report, review_pack = build_report(paths)
    write_json(args.output, report)
    write_json(args.review_pack, review_pack)
    print(
        json.dumps(
            {
                "analysis_version": report["analysis_version"],
                "fixture_count": report["fixture_analysis"]["candidate_count"],
                "broader_valid_candidate_count": report["broader_valid_dataset_analysis"]["candidate_count"],
                "quality_inversion_count": report["fixture_analysis"]["manipulation_analysis"]["quality_inversion_count"],
                "decision": report["policy3_validation_decision"],
                "human_review_performed": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
