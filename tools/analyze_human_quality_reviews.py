from __future__ import annotations

import argparse
import glob
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

try:
    from tools.human_quality_review import CONFIDENCE_LEVELS, LABELS, validate_review_record
    from tools.human_quality_review import import_review_document
    from tools.analyze_policy3_ground_truth import load_saved_valid_candidates
    from tools.generate_with_lmstudio import utc_now, write_json
    from tools.policy3_score_analysis import score_distribution
except ModuleNotFoundError:
    from human_quality_review import CONFIDENCE_LEVELS, LABELS, validate_review_record
    from human_quality_review import import_review_document
    from analyze_policy3_ground_truth import load_saved_valid_candidates
    from generate_with_lmstudio import utc_now, write_json
    from policy3_score_analysis import score_distribution


ANALYSIS_VERSION = "0.11"
LABEL_RANK = {"REJECT": 0, "REVIEW": 1, "ACCEPT": 2}

QUALITY_SIGNAL_CLASSIFICATION = {
    "strong_negative_signal": [
        "DUPLICATE_OPENINGS", "OVERLAPPING_OPENINGS", "OUT_OF_BOUNDS_OPENING",
        "UNRESOLVED_WALL_REFERENCE", "UNRESOLVED_LEVEL_REFERENCE",
        "INCOMPLETE_REQUIRED_GEOMETRY", "INTERNAL_INCONSISTENCY",
    ],
    "weak_negative_signal": [
        "EXTREME_EDGE_PLACEMENT", "SPACING_REQUIRES_REVIEW",
        "DIMENSION_REQUIRES_REVIEW", "PLACEMENT_REQUIRES_REVIEW",
    ],
    "gate_candidate": ["VALID_GEOMETRY", "required_geometry_completeness", "reference_resolution"],
    "warning_only": ["partial_overlap", "collision_severity_pending_human_validation"],
    "neutral_observation": ["position_dispersion", "spacing_dispersion", "dimension_dispersion"],
    "insufficient_evidence": ["positive_reward_signals", "aesthetic_or_use_quality"],
}

SCORE_REDESIGN_REQUIREMENTS = [
    "quality-oriented", "target-free", "explainable",
    "monotonic negative penalties prioritized", "pathologies are never rewarded",
    "neutral baseline", "missingness never improves score", "deterministic",
    "scale behavior documented", "manipulation resistance",
    "human-label agreement improvement demonstrated", "no selection coupling",
    "no ranking coupling",
]


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _deterministic(record: dict[str, Any]) -> dict[str, Any] | None:
    value = record.get("ground_truth")
    return value if isinstance(value, dict) and value.get("label") in LABEL_RANK else None


def _resolved_reviews(reviews: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for review in reviews:
        grouped[review["candidate_reference"]].append(review)
    resolved: dict[str, dict[str, Any]] = {}
    unresolved = []
    for candidate, values in grouped.items():
        adjudicated = [value for value in values if value["reviewer_type"] == "adjudicated"]
        if adjudicated:
            resolved[candidate] = sorted(adjudicated, key=lambda value: (value["review_round"], value["review_id"]))[-1]
            continue
        humans = [value for value in values if value["reviewer_type"] == "human"]
        labels = {value["label"] for value in humans}
        if humans and len(labels) == 1:
            resolved[candidate] = humans[0]
        else:
            unresolved.append(candidate)
    return resolved, sorted(unresolved)


def _deterministic_comparison(
    records_by_candidate: dict[str, dict[str, Any]], reviews: list[dict[str, Any]]
) -> dict[str, Any]:
    confusion = {det: {human: 0 for human in LABELS} for det in LABELS}
    exact = adjacent = severe = 0
    reason_overlaps: list[float] = []
    confidence = {level: {"comparison_count": 0, "exact_count": 0, "exact_rate": None} for level in CONFIDENCE_LEVELS}
    compared = []
    for review in reviews:
        if review["reviewer_type"] != "human":
            continue
        deterministic = _deterministic(records_by_candidate.get(review["candidate_reference"], {}))
        if deterministic is None:
            continue
        det_label, human_label = deterministic["label"], review["label"]
        confusion[det_label][human_label] += 1
        distance = abs(LABEL_RANK[det_label] - LABEL_RANK[human_label])
        exact += distance == 0
        adjacent += distance == 1
        severe += distance == 2
        confidence[review["confidence"]]["comparison_count"] += 1
        confidence[review["confidence"]]["exact_count"] += distance == 0
        left, right = set(deterministic.get("reason_codes", [])), set(review["reason_codes"])
        if left or right:
            reason_overlaps.append(len(left & right) / len(left | right))
        compared.append(review["review_id"])
    for value in confidence.values():
        value["exact_rate"] = _rate(value["exact_count"], value["comparison_count"])
    denominator = len(compared)
    return {
        "comparison_count": denominator,
        "denominator": "individual human reviews joined to deterministic labels",
        "exact_agreement_count": exact,
        "exact_agreement_rate": _rate(exact, denominator),
        "adjacent_disagreement_count": adjacent,
        "adjacent_disagreement_rate": _rate(adjacent, denominator),
        "severe_disagreement_count": severe,
        "severe_disagreement_rate": _rate(severe, denominator),
        "confusion_matrix": confusion,
        "reason_code_agreement": {
            "comparison_count": len(reason_overlaps),
            "mean_jaccard": sum(reason_overlaps) / len(reason_overlaps) if reason_overlaps else None,
        },
        "confidence_agreement": confidence,
        "neither_source_is_absolute_ground_truth": True,
    }


def _reviewer_agreement(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    humans = [review for review in reviews if review["reviewer_type"] == "human"]
    reviewers = sorted({review["reviewer_id"] for review in humans})
    by_candidate: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for review in humans:
        by_candidate[review["candidate_reference"]].append(review)
    pairs = []
    label_stats = {label: {"comparison_count": 0, "agreement_count": 0, "agreement_rate": None} for label in LABELS}
    for values in by_candidate.values():
        for left, right in combinations(values, 2):
            if left["reviewer_id"] == right["reviewer_id"]:
                continue
            agree = left["label"] == right["label"]
            pairs.append(agree)
            for label in LABELS:
                if left["label"] == label or right["label"] == label:
                    label_stats[label]["comparison_count"] += 1
                    label_stats[label]["agreement_count"] += agree
    for value in label_stats.values():
        value["agreement_rate"] = _rate(value["agreement_count"], value["comparison_count"])
    if len(reviewers) < 2:
        status = "NOT_EVALUATED_SINGLE_REVIEWER" if reviewers else "NOT_EVALUATED_NO_HUMAN_REVIEWS"
    elif not pairs:
        status = "NOT_EVALUATED_NO_SHARED_CANDIDATES"
    else:
        status = "DIAGNOSTIC_ONLY"
    return {
        "status": status,
        "reviewer_count": len(reviewers),
        "shared_candidate_count": sum(len({value['reviewer_id'] for value in values}) >= 2 for values in by_candidate.values()),
        "review_pair_count": len(pairs),
        "raw_agreement": _rate(sum(pairs), len(pairs)),
        "label_by_label_agreement": label_stats,
        "cohens_kappa": None,
        "kappa_note": "Not calculated unless a dedicated balanced two-reviewer sample is available.",
    }


def _score_analysis(records_by_candidate: dict[str, dict[str, Any]], resolved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for candidate, review in resolved.items():
        score = records_by_candidate.get(candidate, {}).get("v3_score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            rows.append((candidate, review["label"], float(score)))
    distributions = {
        label: score_distribution([score for _, row_label, score in rows if row_label == label])
        for label in LABELS
    }
    pair_counts = Counter()
    by_pair: dict[str, Counter[str]] = defaultdict(Counter)
    for left, right in combinations(rows, 2):
        if left[1] == right[1]:
            continue
        higher, lower = (left, right) if LABEL_RANK[left[1]] > LABEL_RANK[right[1]] else (right, left)
        key = f"{higher[1]}_OVER_{lower[1]}"
        if higher[2] > lower[2]: outcome = "agreement"
        elif higher[2] < lower[2]: outcome = "disagreement"
        else: outcome = "tie"
        pair_counts[outcome] += 1
        by_pair[key][outcome] += 1
    comparable = sum(pair_counts.values())
    accept_scores = [score for _, label, score in rows if label == "ACCEPT"]
    reject_scores = [score for _, label, score in rows if label == "REJECT"]
    high_reject = sum(score >= min(accept_scores) for score in reject_scores) if accept_scores else 0
    low_accept = sum(score <= max(reject_scores) for score in accept_scores) if reject_scores else 0
    overlap_min = max(min(accept_scores), min(reject_scores)) if accept_scores and reject_scores else None
    overlap_max = min(max(accept_scores), max(reject_scores)) if accept_scores and reject_scores else None
    pairwise = {
        "comparable_pair_count": comparable,
        "agreement_count": pair_counts["agreement"],
        "disagreement_count": pair_counts["disagreement"],
        "tie_count": pair_counts["tie"],
        "agreement_rate": _rate(pair_counts["agreement"], comparable),
        "disagreement_rate": _rate(pair_counts["disagreement"], comparable),
        "tie_rate": _rate(pair_counts["tie"], comparable),
        "by_label_pair": {key: dict(value) for key, value in sorted(by_pair.items())},
    }
    return {
        "status": "DIAGNOSTIC_ONLY" if rows else "NOT_EVALUATED_NO_RESOLVED_HUMAN_LABELS",
        "joined_candidate_count": len(rows),
        "score_by_human_label": distributions,
        "shadow_score_human_pairwise_agreement": pairwise,
        "accept_reject_ranges_overlap": bool(overlap_min is not None and overlap_max is not None and overlap_min <= overlap_max),
        "accept_reject_overlap_interval": [overlap_min, overlap_max] if overlap_min is not None and overlap_max is not None and overlap_min <= overlap_max else None,
        "human_reject_high_score_count": high_reject,
        "human_accept_low_score_count": low_accept,
        "relative_case_definition": "REJECT at/above minimum ACCEPT; ACCEPT at/below maximum REJECT. No fixed threshold.",
        "production_threshold_selected": False,
    }


def analyze_human_quality_reviews(records: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> dict[str, Any]:
    validated = [validate_review_record(review) for review in reviews]
    ids = [review["review_id"] for review in validated]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate review_id in analysis input.")
    records_by_candidate = {str(record.get("candidate_reference")): record for record in records}
    unknown = sorted({review["candidate_reference"] for review in validated} - set(records_by_candidate))
    if unknown:
        raise ValueError(f"Unknown candidate_reference: {', '.join(unknown)}")
    human = [review for review in validated if review["reviewer_type"] == "human"]
    resolved, unresolved = _resolved_reviews(validated)
    reviewed_candidates = {review["candidate_reference"] for review in human}
    return {
        "analysis_version": ANALYSIS_VERSION,
        "human_quality_review_schema_version": "1.0",
        "sample_count": len(records),
        "reviewer_count": len({review["reviewer_id"] for review in human}),
        "human_review_count": len(human),
        "human_reviewed_candidate_count": len(reviewed_candidates),
        "unreviewed_count": len(set(records_by_candidate) - reviewed_candidates),
        "unreviewed_denominator": "unique candidate_reference values in analysis sample",
        "human_review_distribution": {label: sum(review["label"] == label for review in human) for label in LABELS},
        "confidence_distribution": {level: sum(review["confidence"] == level for review in human) for level in CONFIDENCE_LEVELS},
        "unresolved_multi_reviewer_candidates": unresolved,
        "deterministic_vs_human": _deterministic_comparison(records_by_candidate, human),
        "reviewer_agreement": _reviewer_agreement(human),
        "v3_shadow_score_vs_human": _score_analysis(records_by_candidate, resolved),
        "quality_signal_classification": QUALITY_SIGNAL_CLASSIFICATION,
        "score_redesign_requirements": SCORE_REDESIGN_REQUIREMENTS,
        "production_repromotion_ready": False,
        "production_repromotion_decision": "NOT_READY_HUMAN_REVIEW_AND_SCORE_REDESIGN_REQUIRED",
        "selection_connected": False,
        "ranking_implemented": False,
        "v3_formula_changed": False,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline Analysis 0.11 over blind human reviews.")
    parser.add_argument("inputs", nargs="+", help="Saved candidate session paths/globs.")
    parser.add_argument("--review-pack", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, help="Human review schema 1.0 JSON; omit before review.")
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = sorted({Path(match) for pattern in args.inputs for match in glob.glob(pattern, recursive=True)})
    if not paths:
        raise SystemExit("No candidate session files matched.")
    pack = json.loads(args.review_pack.read_text(encoding="utf-8"))
    if pack.get("blind_review_pack_schema_version") != "1.0" or not isinstance(pack.get("items"), list):
        raise SystemExit("Unsupported blind review pack.")
    records, failures = load_saved_valid_candidates(paths, created_at=utc_now())
    by_candidate = {record["candidate_reference"]: record for record in records}
    references = [item.get("candidate_reference") for item in pack["items"] if isinstance(item, dict)]
    missing = sorted(str(reference) for reference in references if reference not in by_candidate)
    if missing:
        raise SystemExit(f"Pack candidate references not found in sessions: {', '.join(missing)}")
    reviews = import_review_document(args.reviews) if args.reviews else []
    analysis = analyze_human_quality_reviews([by_candidate[reference] for reference in references], reviews)
    analysis.update({
        "blind_review_pack_candidate_count": len(references),
        "input_session_count": len(paths),
        "load_failures": failures,
        "offline_only": True,
        "source_json_rewritten": False,
    })
    write_json(args.output, analysis)
    print(json.dumps({
        "analysis_version": analysis["analysis_version"],
        "sample_count": analysis["sample_count"],
        "human_review_count": analysis["human_review_count"],
        "unreviewed_count": analysis["unreviewed_count"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
