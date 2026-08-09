from tools.generation_condition_analysis import analyze_generation_conditions


def _record(index: int, *, structural: str, valid: bool = True) -> dict:
    return {
        "candidate_index": index,
        "final_validation_status": "VALID" if valid else "INVALID",
        "raw_repair_status": "NOT_NEEDED",
        "repair_attempts": 0,
        "malformed": False,
        "generation_error_category": None,
        "candidate_fingerprints": {
            "raw_fingerprint": f"raw-{structural}",
            "structural_fingerprint": structural,
            "coarse_fingerprint": f"coarse-{structural}",
        },
        "candidate_differentiation_metrics": {"value": index},
        "opening_quality_metrics": {"value": index},
    }


def _session(condition: str, records: list[dict]) -> dict:
    return {
        "source_file": f"{condition}.json",
        "session_analyzable": True,
        "model_id": "model-a",
        "prompt_id": "prompt-a",
        "generation_metadata": {
            "generation_condition_id": condition,
            "experiment_pair_id": "pair-a",
        },
        "records": records,
    }


def test_condition_aggregation_uses_explicit_denominators_and_pairs() -> None:
    report = analyze_generation_conditions(
        [
            _session("baseline", [_record(1, structural="same"), _record(2, structural="same")]),
            _session("moderate", [_record(1, structural="one"), _record(2, structural="two", valid=False)]),
        ]
    )
    moderate = report["by_generation_condition"]["moderate"]
    assert moderate["candidate_count"] == 2
    assert moderate["valid_rate"] == 0.5
    assert moderate["structural_diversity"]["comparable_session_count"] == 1
    assert moderate["structural_diversity"]["diverse_session_rate"] == 1.0
    assert moderate["structural_diversity"]["identical_pair_rate"] == 0.0
    paired = report["paired_baseline_comparison"]["by_target_condition"]["moderate"]
    assert paired["paired_session_count"] == 1
    assert paired["diversity_improved_count"] == 1
    assert paired["validity_regressed_count"] == 1


def test_one_candidate_and_unavailable_fingerprints_are_not_comparable() -> None:
    record = _record(1, structural="only")
    record["candidate_fingerprints"] = {}
    report = analyze_generation_conditions([_session("baseline", [record])])
    baseline = report["by_generation_condition"]["baseline"]
    assert baseline["structural_diversity"]["comparable_session_count"] == 0
    assert baseline["structural_diversity"]["diverse_session_rate"] is None
    assert baseline["structural_diversity"]["identical_pair_rate"] is None


def test_mixed_metadata_and_malformed_generation_are_separated() -> None:
    malformed = _record(1, structural="x", valid=False)
    malformed["generation_error_category"] = "JSONExtractionError"
    legacy = _session("baseline", [malformed])
    legacy["generation_metadata"] = {}
    report = analyze_generation_conditions([legacy])
    unavailable = report["by_generation_condition"]["unavailable"]
    assert unavailable["malformed_count"] == 1
    assert unavailable["malformed_rate"] == 1.0
