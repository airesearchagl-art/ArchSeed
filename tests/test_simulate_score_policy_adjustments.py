from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.simulate_score_policy_adjustments import (
    FIXTURES,
    POLICY_IDS,
    fixture_results,
    load_saved_sessions,
    main,
    simulate_record,
    summarize_saved_sessions,
)


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "simulate_score_policy_adjustments.py"


def fixture(name: str) -> dict:
    return next(item for item in FIXTURES if item["name"] == name)


def test_design_simulation_script_exists() -> None:
    assert SCRIPT.is_file()


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_simulation_is_deterministic(policy_id: str) -> None:
    record = fixture("standard")
    assert simulate_record(policy_id, record) == simulate_record(
        policy_id, record
    )


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_invalid_candidate_is_not_calculated(policy_id: str) -> None:
    result = simulate_record(policy_id, fixture("invalid"))
    assert result["score"] is None
    assert result["raw_score"] is None
    assert result["status"] == "NOT_CALCULATED"


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_extreme_aspect_scores_below_standard(policy_id: str) -> None:
    standard = simulate_record(policy_id, fixture("standard"))
    extreme = simulate_record(policy_id, fixture("aspect_very_extreme"))
    assert extreme["score"] < standard["score"]


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_low_opening_ratio_scores_below_standard(policy_id: str) -> None:
    standard = simulate_record(policy_id, fixture("standard"))
    low = simulate_record(policy_id, fixture("opening_ratio_low"))
    assert low["score"] < standard["score"]


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_partial_does_not_outscore_complete_standard(policy_id: str) -> None:
    standard = simulate_record(policy_id, fixture("standard"))
    partial = simulate_record(policy_id, fixture("partial"))
    assert partial["status"] == "PARTIAL"
    assert partial["score"] < standard["score"]


def test_opening_presence_only_affects_proposal_a_score() -> None:
    standard = fixture("standard")
    door_only = {
        **standard,
        "metrics": {
            **standard["metrics"],
            "has_window": False,
        },
    }
    a_standard = simulate_record(POLICY_IDS[0], standard)
    a_door_only = simulate_record(POLICY_IDS[0], door_only)
    b_standard = simulate_record(POLICY_IDS[1], standard)
    b_door_only = simulate_record(POLICY_IDS[1], door_only)
    assert a_door_only["score"] < a_standard["score"]
    assert b_door_only["score"] == b_standard["score"]
    assert any(
        "observational metadata" in warning
        for warning in b_door_only["warnings"]
    )


def test_repair_is_gate_metadata_in_proposal_b() -> None:
    standard = simulate_record(POLICY_IDS[1], fixture("standard"))
    repaired = simulate_record(POLICY_IDS[1], fixture("repaired"))
    assert repaired["score"] == standard["score"]
    assert any("not scored" in warning for warning in repaired["warnings"])


def test_fixture_matrix_contains_every_policy_and_fixture() -> None:
    results = fixture_results()
    assert tuple(results) == POLICY_IDS
    assert all(len(items) == len(FIXTURES) for items in results.values())
    assert results["A_CONTINUOUS_WEIGHTED"][0][
        "proposed_score_version"
    ] == "2.1"
    assert results["B_GATE_CONTINUOUS"][0][
        "proposed_score_version"
    ] == "3.0"
    assert all(
        item["proposed_breakdown_schema_version"] == "3"
        for items in results.values()
        for item in items
    )


def write_session(path: Path) -> None:
    candidates = []
    for index, item in enumerate(
        (
            fixture("standard"),
            fixture("aspect_moderately_extreme"),
            fixture("opening_ratio_low"),
        ),
        start=1,
    ):
        candidates.append(
            {
                "candidate_index": index,
                "quality_metrics": item["metrics"],
                "final_validation_status": item["validation_status"],
                "quality_metrics_status": item["metrics_status"],
                "repair_status": item["repair_status"],
            }
        )
    path.write_text(
        json.dumps({"candidates": candidates}),
        encoding="utf-8",
    )


@pytest.mark.parametrize("policy_id", POLICY_IDS)
def test_saved_session_summary_reports_distribution_and_variance(
    tmp_path: Path,
    policy_id: str,
) -> None:
    source = tmp_path / "session.json"
    write_session(source)
    sessions = load_saved_sessions([str(source)])
    summary = summarize_saved_sessions(policy_id, sessions)
    assert summary["session_count"] == 1
    assert summary["candidate_count"] == 3
    assert summary["distribution"]["unique_score_count"] >= 2
    assert summary["distribution"]["standard_deviation"] > 0
    assert any(value > 0 for value in summary["component_variance"].values())


def test_cli_writes_simulation_without_modifying_input(tmp_path: Path) -> None:
    source = tmp_path / "session.json"
    output = tmp_path / "simulation.json"
    write_session(source)
    before = source.read_bytes()
    assert main(["--input", str(source), "--output", str(output)]) == 0
    assert source.read_bytes() == before
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["simulation_only"] is True
    assert set(payload["saved_session_results"]) == set(POLICY_IDS)


def test_simulation_has_no_network_or_dangerous_execution() -> None:
    source = SCRIPT.read_text(encoding="utf-8").lower()
    for token in (
        "urlopen",
        "requests",
        "httpx",
        "socket",
        "subprocess",
        "eval(",
        "exec(",
        "system(",
        "spawn(",
        "importlib",
    ):
        assert token not in source
