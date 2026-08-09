from __future__ import annotations

import argparse
import glob
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from tools.analyze_candidate_scores import normalize_candidate_record
    from tools.candidate_quality_score_v3 import calculate_quality_score_v3
    from tools.generate_with_lmstudio import utc_now, write_json
    from tools.policy3_score_analysis import analyze_policy3_scores, score_distribution
except ModuleNotFoundError:
    from analyze_candidate_scores import normalize_candidate_record
    from candidate_quality_score_v3 import calculate_quality_score_v3
    from generate_with_lmstudio import utc_now, write_json
    from policy3_score_analysis import analyze_policy3_scores, score_distribution


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _load(paths: list[Path]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    documents: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(
                payload.get("candidates"), list
            ):
                raise ValueError("JSON does not contain a candidate array")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures.append({"source_file": str(path), "error": str(exc)})
            continue
        selected_path = payload.get("selected_candidate")
        reevaluated = []
        comparisons = []
        for raw in payload["candidates"]:
            if not isinstance(raw, dict):
                continue
            result = calculate_quality_score_v3(
                final_validation_status=str(
                    raw.get("final_validation_status", "INVALID")
                ),
                opening_quality_metrics=raw.get("opening_quality_metrics"),
                candidate_quality_metrics=raw.get("candidate_quality_metrics"),
                candidate_differentiation_metrics=raw.get(
                    "candidate_differentiation_metrics"
                ),
            )
            merged = {**raw, **result}
            merged["selected"] = bool(
                isinstance(selected_path, str)
                and raw.get("json_path") == selected_path
            )
            normalized = normalize_candidate_record(
                merged,
                source_file=path.as_posix(),
                selected_candidate_path=(
                    selected_path if isinstance(selected_path, str) else None
                ),
            )
            reevaluated.append(normalized)
            comparisons.append(
                {
                    "candidate_index": raw.get("candidate_index"),
                    "v2": (
                        _finite(raw.get("quality_score"))
                        if raw.get("quality_score_version") == "2.0"
                        else None
                    ),
                    "v3": _finite(result.get("score_total")),
                }
            )
        metadata = payload.get("generation_metadata")
        documents.append(
            {
                "source_file": path.as_posix(),
                "session_analyzable": True,
                "model_id": payload.get("model_id", "unreported"),
                "prompt_id": payload.get("prompt_id", "unreported"),
                "generation_metadata": metadata if isinstance(metadata, dict) else {},
                "records": reevaluated,
                "comparisons": comparisons,
            }
        )
    return documents, failures


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def _comparison(documents: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [
        pair
        for document in documents
        for pair in document["comparisons"]
        if pair["v2"] is not None and pair["v3"] is not None
    ]
    v2_scores = [pair["v2"] for pair in pairs]
    v3_scores = [pair["v3"] for pair in pairs]
    deltas = [v3 - v2 for v2, v3 in zip(v2_scores, v3_scores)]
    sessions = []
    for document in documents:
        comparable = [
            pair
            for pair in document["comparisons"]
            if pair["v2"] is not None and pair["v3"] is not None
        ]
        if len(comparable) < 2:
            continue
        v2 = [pair["v2"] for pair in comparable]
        v3 = [pair["v3"] for pair in comparable]
        pairwise_changed = 0
        pairwise_comparisons = 0
        for left_index, left in enumerate(comparable):
            for right in comparable[left_index + 1 :]:
                v2_sign = _sign(left["v2"] - right["v2"])
                v3_sign = _sign(left["v3"] - right["v3"])
                pairwise_comparisons += 1
                pairwise_changed += int(v2_sign != v3_sign)
        v2_top_count = v2.count(max(v2))
        v3_top_count = v3.count(max(v3))
        sessions.append(
            {
                "source_file": document["source_file"],
                "candidate_count": len(comparable),
                "v2_all_equal": len(set(v2)) == 1,
                "v3_all_equal": len(set(v3)) == 1,
                "v2_top_tied": v2_top_count > 1,
                "v3_top_tied": v3_top_count > 1,
                "top_tie_count_improved": v3_top_count < v2_top_count,
                "pairwise_order_change_count": pairwise_changed,
                "pairwise_comparison_count": pairwise_comparisons,
                "rank_order_changed": pairwise_changed > 0,
            }
        )

    def rate(field: str) -> float | None:
        return (
            sum(bool(session[field]) for session in sessions) / len(sessions)
            if sessions
            else None
        )

    return {
        "comparison_scope": "same saved candidate records with finite v2 and v3 scores",
        "paired_candidate_count": len(pairs),
        "comparable_session_count": len(sessions),
        "v2_score_distribution": score_distribution(v2_scores),
        "v3_score_distribution": score_distribution(v3_scores),
        "score_delta_v3_minus_v2": score_distribution(deltas),
        "v2_top_score_tie_rate": rate("v2_top_tied"),
        "v3_top_score_tie_rate": rate("v3_top_tied"),
        "v2_all_candidates_equal_rate": rate("v2_all_equal"),
        "v3_all_candidates_equal_rate": rate("v3_all_equal"),
        "sessions_with_top_tie_count_improvement": sum(
            session["top_tie_count_improved"] for session in sessions
        ),
        "rank_order_change_session_rate": rate("rank_order_changed"),
        "pairwise_order_change_count": sum(
            session["pairwise_order_change_count"] for session in sessions
        ),
        "pairwise_comparison_count": sum(
            session["pairwise_comparison_count"] for session in sessions
        ),
        "diagnostic_only_not_production_ranking": True,
        "sessions": sessions,
    }


def reevaluate(paths: list[Path], *, generated_at: str | None = None) -> dict[str, Any]:
    documents, failures = _load(paths)
    policy3 = analyze_policy3_scores(documents)
    status_counts = Counter(
        record.get("score_status", "unreported")
        for document in documents
        for record in document["records"]
    )
    original_v2_scored = sum(
        pair["v2"] is not None
        for document in documents
        for pair in document["comparisons"]
    )
    return {
        "analysis_version": "0.9",
        "generated_at": generated_at or utc_now(),
        "offline_only": True,
        "v3_policy_status": "SHADOW",
        "saved_json_rewritten": False,
        "input_file_count": len(paths),
        "parsed_file_count": len(documents),
        "failed_files": failures,
        "candidate_count": sum(len(document["records"]) for document in documents),
        "original_v2_scored_candidate_count": original_v2_scored,
        "reevaluation_status_distribution": dict(sorted(status_counts.items())),
        "policy3_score_analysis": policy3,
        "v2_vs_v3_comparison": _comparison(documents),
        "interpretation_boundaries": {
            "score_correctness_proven": False,
            "tie_reduction_is_sufficient_for_quality": False,
            "selected_highest_mismatch_is_a_bug": False,
            "production_ranking_created": False,
            "shadow_score_promoted_to_production": False,
            "unique_scores_imply_quality_improvement": False,
        },
    }


def _paths(patterns: list[str]) -> list[Path]:
    return sorted(
        {
            Path(match)
            for pattern in patterns
            for match in glob.glob(pattern, recursive=True)
        },
        key=lambda path: path.as_posix(),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline Policy 3 reevaluation of saved candidate sessions."
    )
    parser.add_argument("inputs", nargs="+", help="Session paths or glob patterns.")
    parser.add_argument("--output", type=Path, help="Optional ignored analysis JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = _paths(args.inputs)
    if not paths:
        print("No candidate session files matched.", file=sys.stderr)
        return 2
    report = reevaluate(paths)
    if args.output:
        write_json(args.output, report)
        print(f"WROTE OFFLINE ANALYSIS: {args.output}")
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
