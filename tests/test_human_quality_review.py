from __future__ import annotations

import json
from copy import deepcopy

import pytest

from tools.analyze_human_quality_reviews import ANALYSIS_VERSION, analyze_human_quality_reviews
from tools.analyze_policy3_ground_truth import build_blind_review_pack
from tools.human_quality_review import (
    HUMAN_QUALITY_REVIEW_SCHEMA_VERSION,
    REASON_CODES,
    build_pilot_review_pack,
    build_review_template,
    create_review_record,
    import_review_document,
    render_review_pack_markdown,
    validate_review_record,
)
from tools.policy3_quality_fixtures import archseed, evaluate_candidate, opening


NOW = "2026-08-09T00:00:00Z"


def review(
    review_id: str,
    candidate: str,
    label: str = "ACCEPT",
    *,
    reviewer: str = "reviewer_01",
    confidence: str = "HIGH",
    reviewer_type: str = "human",
    sources: list[str] | None = None,
):
    return create_review_record(
        review_id=review_id,
        candidate_reference=candidate,
        reviewer_id=reviewer,
        reviewer_type=reviewer_type,
        review_round=1,
        label=label,
        reason_codes=["VALID_GEOMETRY"] if label == "ACCEPT" else ["PLACEMENT_REQUIRES_REVIEW"],
        confidence=confidence,
        notes="",
        score_visible=False,
        created_at=NOW,
        source_review_ids=sources,
    )


def record(reference: str, label: str, score: float):
    value = evaluate_candidate(archseed([opening(1000)]), candidate_reference=reference)
    value["ground_truth"]["label"] = label
    value["v3_score"] = score
    return value


def test_schema_serialization_and_deterministic_reason_order() -> None:
    value = create_review_record(
        review_id="r1", candidate_reference="c1", reviewer_id="reviewer_01",
        reviewer_type="human", review_round=1, label="REVIEW",
        reason_codes=["PLACEMENT_REQUIRES_REVIEW", "EXTREME_EDGE_PLACEMENT"],
        confidence="MEDIUM", notes="check", score_visible=False, created_at=NOW,
    )
    restored = json.loads(json.dumps(value))
    assert validate_review_record(restored) == value
    assert value["schema_version"] == HUMAN_QUALITY_REVIEW_SCHEMA_VERSION == "1.0"
    assert value["reason_codes"] == ["EXTREME_EDGE_PLACEMENT", "PLACEMENT_REQUIRES_REVIEW"]


@pytest.mark.parametrize(("field", "value", "message"), [
    ("label", "GOOD", "label"),
    ("confidence", "SURE", "confidence"),
    ("reviewer_id", "Alice Example", "anonymous"),
    ("score_visible", True, "score_visible=false"),
])
def test_invalid_contract_values_are_rejected(field: str, value: object, message: str) -> None:
    candidate = review("r1", "c1")
    candidate[field] = value
    with pytest.raises(ValueError, match=message):
        validate_review_record(candidate)


def test_missing_reviewer_is_rejected() -> None:
    value = review("r1", "c1")
    del value["reviewer_id"]
    with pytest.raises(ValueError, match="missing fields"):
        validate_review_record(value)


def test_import_valid_document_and_reject_duplicate_or_malformed() -> None:
    value = review("r1", "c1")
    assert import_review_document({"schema_version": "1.0", "reviews": [value]}) == [value]
    with pytest.raises(ValueError, match="Duplicate"):
        import_review_document({"schema_version": "1.0", "reviews": [value, value]})
    with pytest.raises(ValueError, match="reviews array"):
        import_review_document({"schema_version": "1.0", "reviews": {}})


def test_adjudication_preserves_provenance_and_rejects_unknown_source() -> None:
    first, second = review("r1", "c1"), review("r2", "c1", "REJECT", reviewer="reviewer_02")
    final = review("a1", "c1", "REVIEW", reviewer="reviewer_adjudicator", reviewer_type="adjudicated", sources=["r1", "r2"])
    imported = import_review_document({"schema_version": "1.0", "reviews": [first, second, final]})
    assert len(imported) == 3
    assert imported[-1]["source_review_ids"] == ["r1", "r2"]
    broken = deepcopy(final)
    broken["source_review_ids"] = ["r1", "missing"]
    with pytest.raises(ValueError, match="same candidate"):
        import_review_document({"schema_version": "1.0", "reviews": [first, second, broken]})


def test_blind_pack_excludes_anchoring_fields_and_renders_markdown() -> None:
    candidate = archseed([opening(1000)])
    value = evaluate_candidate(candidate, candidate_reference="c1")
    value.update({"candidate": candidate, "model_id": "secret-model", "prompt_id": "p1", "generation_condition_id": "moderate", "selected": True})
    pack = build_blind_review_pack([value])
    rendered = json.dumps(pack["items"]).lower()
    markdown = render_review_pack_markdown(pack).lower()
    for forbidden in ("v3_score", "v2_score", "quality_score", "ground_truth", "model_id", "secret-model", "generation_condition", "selected", "highest"):
        assert forbidden not in rendered
        assert forbidden not in markdown
    assert pack["score_hidden"] is True
    assert pack["items"][0]["opening_summary"][0]["wall"] == "north"


def test_zero_review_analysis_has_explicit_denominators() -> None:
    analysis = analyze_human_quality_reviews([record("c1", "ACCEPT", 80)], [])
    assert analysis["analysis_version"] == ANALYSIS_VERSION == "0.11"
    assert analysis["human_review_count"] == 0
    assert analysis["unreviewed_count"] == 1
    assert analysis["deterministic_vs_human"]["exact_agreement_rate"] is None
    assert analysis["reviewer_agreement"]["status"] == "NOT_EVALUATED_NO_HUMAN_REVIEWS"


def test_confusion_severe_disagreement_and_confidence_agreement() -> None:
    records = [record("c1", "ACCEPT", 80), record("c2", "REVIEW", 70), record("c3", "REJECT", 60)]
    reviews = [review("r1", "c1", "REJECT"), review("r2", "c2", "REVIEW"), review("r3", "c3", "REJECT", confidence="LOW")]
    result = analyze_human_quality_reviews(records, reviews)["deterministic_vs_human"]
    assert result["comparison_count"] == 3
    assert result["exact_agreement_count"] == 2
    assert result["severe_disagreement_count"] == 1
    assert result["confusion_matrix"]["ACCEPT"]["REJECT"] == 1
    assert result["confidence_agreement"]["LOW"]["exact_rate"] == 1


def test_pairwise_shadow_score_and_relative_high_low_cases() -> None:
    records = [record("a", "ACCEPT", 50), record("v", "REVIEW", 70), record("r", "REJECT", 90)]
    reviews = [review("r1", "a", "ACCEPT"), review("r2", "v", "REVIEW"), review("r3", "r", "REJECT")]
    result = analyze_human_quality_reviews(records, reviews)["v3_shadow_score_vs_human"]
    pairwise = result["shadow_score_human_pairwise_agreement"]
    assert pairwise["comparable_pair_count"] == 3
    assert pairwise["disagreement_count"] == 3
    assert result["human_reject_high_score_count"] == 1
    assert result["human_accept_low_score_count"] == 1
    assert result["production_threshold_selected"] is False


def test_single_and_multi_reviewer_agreement() -> None:
    records = [record("c1", "ACCEPT", 80)]
    single = analyze_human_quality_reviews(records, [review("r1", "c1")])
    assert single["reviewer_agreement"]["status"] == "NOT_EVALUATED_SINGLE_REVIEWER"
    multi = analyze_human_quality_reviews(records, [review("r1", "c1"), review("r2", "c1", reviewer="reviewer_02")])
    assert multi["reviewer_agreement"]["status"] == "DIAGNOSTIC_ONLY"
    assert multi["reviewer_agreement"]["raw_agreement"] == 1


def test_unknown_candidate_is_rejected_and_old_ground_truth_remains_compatible() -> None:
    existing = record("c1", "ACCEPT", 80)
    assert existing["ground_truth"]["schema_version"] == "1.0"
    with pytest.raises(ValueError, match="Unknown candidate_reference"):
        analyze_human_quality_reviews([existing], [review("r1", "missing")])


def _source_blind_pack() -> dict:
    records = []
    for index in range(1, 7):
        candidate = archseed([opening(500 * index)])
        value = evaluate_candidate(candidate, candidate_reference=f"candidate:{index}")
        value.update({
            "candidate": candidate,
            "model_id": f"secret-model-{index}",
            "prompt_id": f"secret-prompt-{index}",
            "generation_condition_id": "secret-condition",
            "selected": index == 1,
        })
        records.append(value)
    return build_blind_review_pack(records)


def test_pilot_pack_contains_exactly_five_in_requested_order() -> None:
    pack = build_pilot_review_pack(
        _source_blind_pack(),
        ["blind_006", "blind_002", "blind_004", "blind_001", "blind_005"],
    )

    assert pack["candidate_count"] == 5
    assert [item["blind_review_id"] for item in pack["items"]] == [
        "HR-PILOT-001", "HR-PILOT-002", "HR-PILOT-003",
        "HR-PILOT-004", "HR-PILOT-005",
    ]
    assert [item["source_blind_review_id"] for item in pack["items"]] == [
        "blind_006", "blind_002", "blind_004", "blind_001", "blind_005",
    ]
    assert pack["allowed_reason_codes"] == list(REASON_CODES)
    assert pack["human_review_performed"] is False


@pytest.mark.parametrize(
    "ids",
    [
        ["blind_001"] * 5,
        ["blind_001", "blind_002", "blind_003", "blind_004"],
        ["blind_001", "blind_002", "blind_003", "blind_004", "missing"],
    ],
)
def test_pilot_pack_rejects_invalid_selection(ids: list[str]) -> None:
    with pytest.raises(ValueError):
        build_pilot_review_pack(_source_blind_pack(), ids)


def test_pilot_markdown_is_complete_and_anchoring_fields_are_absent() -> None:
    pack = build_pilot_review_pack(
        _source_blind_pack(),
        ["blind_001", "blind_002", "blind_003", "blind_004", "blind_005"],
    )
    markdown = render_review_pack_markdown(pack)
    serialized_items = json.dumps(pack["items"]).lower()

    assert markdown.count("## Candidate HR-PILOT-") == 5
    assert markdown.count("- [ ] ACCEPT") == 5
    assert markdown.count("- [ ] HIGH") == 5
    for code in REASON_CODES:
        assert markdown.count(f"- [ ] {code}") == 5
    for forbidden in (
        "v3_score", "v2_score", "quality_score", "ground_truth", "model_id",
        "secret-model", "prompt_id", "secret-prompt", "generation_condition_id",
        "secret-condition", "selected", "highest", "prior_label",
    ):
        assert forbidden not in serialized_items


def test_unreviewed_json_template_keeps_human_fields_null() -> None:
    pack = build_pilot_review_pack(
        _source_blind_pack(),
        ["blind_001", "blind_002", "blind_003", "blind_004", "blind_005"],
    )
    template = build_review_template(pack)

    assert template["schema_version"] == "1.0"
    assert template["template_status"] == "UNREVIEWED"
    assert template["human_review_performed"] is False
    assert len(template["reviews"]) == 5
    assert all(review["label"] is None for review in template["reviews"])
    assert all(review["confidence"] is None for review in template["reviews"])
    assert all(review["created_at"] is None for review in template["reviews"])
    assert all(review["score_visible"] is False for review in template["reviews"])
    assert all(review["reason_codes"] == [] for review in template["reviews"])
