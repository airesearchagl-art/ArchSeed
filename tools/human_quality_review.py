from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


HUMAN_QUALITY_REVIEW_SCHEMA_VERSION = "1.0"
LABELS = ("ACCEPT", "REVIEW", "REJECT")
CONFIDENCE_LEVELS = ("LOW", "MEDIUM", "HIGH")
REVIEWER_TYPES = ("human", "deterministic", "adjudicated")
REASON_CODES = (
    "VALID_GEOMETRY",
    "DUPLICATE_OPENINGS",
    "OVERLAPPING_OPENINGS",
    "OUT_OF_BOUNDS_OPENING",
    "IMPLAUSIBLE_DIMENSION",
    "INCOMPLETE_REQUIRED_GEOMETRY",
    "UNRESOLVED_WALL_REFERENCE",
    "UNRESOLVED_LEVEL_REFERENCE",
    "EXTREME_EDGE_PLACEMENT",
    "INTERNAL_INCONSISTENCY",
    "SPACING_REQUIRES_REVIEW",
    "DIMENSION_REQUIRES_REVIEW",
    "PLACEMENT_REQUIRES_REVIEW",
    "INSUFFICIENT_INFORMATION",
)
_REASON_ORDER = {code: index for index, code in enumerate(REASON_CODES)}
_ANONYMOUS_REVIEWER = re.compile(r"^reviewer_[A-Za-z0-9_-]+$")


def ordered_reason_codes(codes: list[str]) -> list[str]:
    if not isinstance(codes, list) or any(code not in _REASON_ORDER for code in codes):
        raise ValueError("Unsupported human review reason code.")
    return sorted(set(codes), key=_REASON_ORDER.__getitem__)


def create_review_record(
    *,
    review_id: str,
    candidate_reference: str,
    reviewer_id: str,
    reviewer_type: str,
    review_round: int,
    label: str,
    reason_codes: list[str],
    confidence: str,
    notes: str,
    created_at: str,
    score_visible: bool = False,
    source_review_ids: list[str] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "schema_version": HUMAN_QUALITY_REVIEW_SCHEMA_VERSION,
        "review_id": review_id,
        "candidate_reference": candidate_reference,
        "reviewer_id": reviewer_id,
        "reviewer_type": reviewer_type,
        "review_round": review_round,
        "label": label,
        "reason_codes": ordered_reason_codes(reason_codes),
        "confidence": confidence,
        "notes": notes,
        "score_visible": score_visible,
        "created_at": created_at,
    }
    if source_review_ids is not None:
        record["source_review_ids"] = list(source_review_ids)
    return validate_review_record(record)


def validate_review_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("Human review record must be an object.")
    required = {
        "schema_version", "review_id", "candidate_reference", "reviewer_id",
        "reviewer_type", "review_round", "label", "reason_codes", "confidence",
        "notes", "score_visible", "created_at",
    }
    missing = sorted(required - set(record))
    if missing:
        raise ValueError(f"Human review record missing fields: {', '.join(missing)}")
    if record["schema_version"] != HUMAN_QUALITY_REVIEW_SCHEMA_VERSION:
        raise ValueError("Unsupported human review schema version.")
    for field in ("review_id", "candidate_reference", "created_at"):
        if not isinstance(record[field], str) or not record[field].strip():
            raise ValueError(f"{field} must be a non-empty string.")
    if not isinstance(record["reviewer_id"], str) or not _ANONYMOUS_REVIEWER.fullmatch(record["reviewer_id"]):
        raise ValueError("reviewer_id must be an anonymous reviewer_* identifier.")
    if record["reviewer_type"] not in REVIEWER_TYPES:
        raise ValueError("Unsupported reviewer_type.")
    if isinstance(record["review_round"], bool) or not isinstance(record["review_round"], int) or record["review_round"] < 1:
        raise ValueError("review_round must be a positive integer.")
    if record["label"] not in LABELS:
        raise ValueError("Unsupported human review label.")
    if record["confidence"] not in CONFIDENCE_LEVELS:
        raise ValueError("Unsupported human review confidence.")
    if record["score_visible"] is not False:
        raise ValueError("Blind human review requires score_visible=false.")
    if not isinstance(record["notes"], str):
        raise ValueError("notes must be a string.")
    ordered = ordered_reason_codes(record["reason_codes"])
    if record["reason_codes"] != ordered:
        raise ValueError("reason_codes must be unique and deterministically ordered.")
    sources = record.get("source_review_ids")
    if record["reviewer_type"] == "adjudicated":
        if not isinstance(sources, list) or len(sources) < 2 or any(not isinstance(value, str) or not value for value in sources):
            raise ValueError("Adjudicated reviews require at least two source_review_ids.")
        if len(sources) != len(set(sources)):
            raise ValueError("source_review_ids must be unique.")
    elif sources is not None:
        raise ValueError("source_review_ids are only valid for adjudicated reviews.")
    return record


def import_review_document(source: str | Path | dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    if isinstance(source, (str, Path)):
        try:
            payload = json.loads(Path(source).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Unable to load human review JSON: {exc}") from exc
    else:
        payload = source
    if isinstance(payload, dict):
        if payload.get("schema_version") != HUMAN_QUALITY_REVIEW_SCHEMA_VERSION:
            raise ValueError("Unsupported human review document schema version.")
        reviews = payload.get("reviews")
    else:
        reviews = payload
    if not isinstance(reviews, list):
        raise ValueError("Human review document must contain a reviews array.")
    validated = [validate_review_record(review) for review in reviews]
    ids = [review["review_id"] for review in validated]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate review_id in human review document.")
    candidates = {review["candidate_reference"] for review in validated}
    for review in validated:
        if review["reviewer_type"] == "adjudicated":
            source_ids = set(review["source_review_ids"])
            known = {item["review_id"] for item in validated if item["candidate_reference"] == review["candidate_reference"]}
            if not source_ids <= known:
                raise ValueError("Adjudication source_review_ids must reference reviews for the same candidate.")
    del candidates
    return validated


def render_review_pack_markdown(pack: dict[str, Any]) -> str:
    lines = [
        "# Blind Human Quality Review",
        "",
        "Score・model・generation condition・既存labelを参照せず、geometryのみで評価する。",
        "",
    ]
    for item in pack.get("items", []):
        lines.extend([
            f"## {item['blind_review_id']}",
            "",
            f"Candidate: `{item['candidate_reference']}`",
            "",
            f"Geometry: `{json.dumps(item['geometry_summary'], ensure_ascii=False, sort_keys=True)}`",
            "",
            "Openings:",
            "",
        ])
        openings = item.get("opening_summary", [])
        if openings:
            lines.extend(f"- `{json.dumps(value, ensure_ascii=False, sort_keys=True)}`" for value in openings)
        else:
            lines.append("- なし")
        lines.extend([
            "",
            f"Non-score warnings: `{json.dumps(item.get('non_score_warnings', []), ensure_ascii=False)}`",
            "",
            "- Label: ACCEPT / REVIEW / REJECT",
            "- Reason codes:",
            "- Confidence: LOW / MEDIUM / HIGH",
            "- Notes:",
            "",
        ])
    return "\n".join(lines)
