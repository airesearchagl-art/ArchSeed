from __future__ import annotations

from copy import deepcopy
from typing import Any

try:
    from tools.candidate_differentiation_metrics import calculate_candidate_differentiation_metrics
    from tools.candidate_opening_quality import calculate_opening_quality_metrics
    from tools.candidate_policy3_metrics import calculate_policy3_foundation_metrics
    from tools.candidate_quality import calculate_candidate_quality
    from tools.candidate_quality_score import calculate_quality_score_v2
    from tools.candidate_quality_score_v3 import calculate_quality_score_v3
    from tools.policy3_quality_ground_truth import create_ground_truth_record
    from tools.validate_archseed import ValidationError, validate_archseed
except ModuleNotFoundError:
    from candidate_differentiation_metrics import calculate_candidate_differentiation_metrics
    from candidate_opening_quality import calculate_opening_quality_metrics
    from candidate_policy3_metrics import calculate_policy3_foundation_metrics
    from candidate_quality import calculate_candidate_quality
    from candidate_quality_score import calculate_quality_score_v2
    from candidate_quality_score_v3 import calculate_quality_score_v3
    from policy3_quality_ground_truth import create_ground_truth_record
    from validate_archseed import ValidationError, validate_archseed


FIXTURE_CREATED_AT = "2026-08-09T00:00:00Z"


def opening(
    offset: float,
    *,
    opening_type: str = "window",
    wall: str = "north",
    level: Any = "Level 1",
    width: float = 1000,
    height: float = 1000,
    sill: float | None = 900,
) -> dict[str, Any]:
    value = {
        "type": opening_type,
        "level": level,
        "wall": wall,
        "offset_mm": offset,
        "width_mm": width,
        "height_mm": height,
    }
    if sill is not None:
        value["sill_height_mm"] = sill
    return value


def archseed(openings: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schemaVersion": "archseed.v0.1",
        "project": {"name": "Policy 3 independent ground-truth fixture"},
        "units": "mm",
        "building": {
            "footprint": {"width": 10_000, "depth": 8_000},
            "levels": [{"name": "Level 1", "height": 3000}],
            "roof": {"type": "flat", "parapetHeight": 300},
            "openings": openings,
        },
    }


def build_pathological_fixtures() -> dict[str, dict[str, Any]]:
    missing_geometry = opening(1000)
    del missing_geometry["width_mm"]
    return {
        "exact_duplicate_openings": {
            "candidate": archseed([opening(1000), opening(1000)]),
            "expected_label": "REJECT",
        },
        "complete_overlap_same_wall": {
            "candidate": archseed(
                [
                    opening(1000, opening_type="window", width=900, height=2100, sill=0),
                    opening(1000, opening_type="door", width=900, height=2100, sill=0),
                ]
            ),
            "expected_label": "REJECT",
        },
        "containment_overlap": {
            "candidate": archseed(
                [
                    opening(1000, width=2000, height=1800, sill=500),
                    opening(1400, width=800, height=1000, sill=700),
                ]
            ),
            "expected_label": "REJECT",
        },
        "partial_overlap": {
            "candidate": archseed([opening(1000), opening(1800)]),
            "expected_label": "REVIEW",
        },
        "touching_only": {
            "candidate": archseed([opening(1000), opening(2000)]),
            "expected_label": "ACCEPT",
        },
        "repeated_dimensions_without_collision": {
            "candidate": archseed([opening(1000), opening(3000), opening(5000)]),
            "expected_label": "ACCEPT",
        },
        "perfectly_even_spacing": {
            "candidate": archseed([opening(1000), opening(3000), opening(5000)]),
            "expected_label": "ACCEPT",
        },
        "asymmetric_valid_placement": {
            "candidate": archseed([opening(800), opening(3100), opening(6900)]),
            "expected_label": "ACCEPT",
        },
        "edge_near_in_bounds": {
            "candidate": archseed([opening(100)]),
            "expected_label": "REVIEW",
        },
        "out_of_bounds_opening": {
            "candidate": archseed([opening(9500, width=1000)]),
            "expected_label": "REJECT",
        },
        "missing_required_geometry": {
            "candidate": archseed([missing_geometry]),
            "expected_label": "REJECT",
        },
        "unresolved_wall_reference": {
            "candidate": archseed([opening(1000, wall="diagonal")]),
            "expected_label": "REJECT",
        },
        "unresolved_level": {
            "candidate": archseed([opening(1000, level="Unknown")]),
            "expected_label": "REJECT",
        },
        "plausible_mixed_door_window": {
            "candidate": archseed(
                [
                    opening(1000, opening_type="door", wall="south", width=900, height=2100, sill=0),
                    opening(3000, wall="north", width=1400, height=1200, sill=900),
                ]
            ),
            "expected_label": "ACCEPT",
        },
        "dimension_variation_valid": {
            "candidate": archseed(
                [
                    opening(800, width=800, height=900),
                    opening(3000, width=1200, height=1200),
                    opening(5600, width=1600, height=1500, sill=700),
                ]
            ),
            "expected_label": "ACCEPT",
        },
        "zero_openings_schema_legal": {
            "candidate": archseed([]),
            "expected_label": "REVIEW",
        },
    }


def evaluate_candidate(
    candidate: dict[str, Any],
    *,
    candidate_reference: str,
    source: str = "synthetic_fixture",
    created_at: str = FIXTURE_CREATED_AT,
) -> dict[str, Any]:
    try:
        validate_archseed(candidate)
        validation_status = "VALID"
        validation_message = "VALID"
    except ValidationError as exc:
        validation_status = "INVALID"
        validation_message = str(exc)

    legacy_quality = calculate_candidate_quality(
        candidate,
        repaired=False,
        validation_status=validation_status,
    )
    opening_metrics = calculate_opening_quality_metrics(
        candidate, validation_status=validation_status
    )
    quality_metrics = calculate_policy3_foundation_metrics(
        candidate, validation_status=validation_status
    )
    differentiation_metrics = calculate_candidate_differentiation_metrics(
        candidate, validation_status=validation_status
    )
    v2 = calculate_quality_score_v2(
        legacy_quality["quality_metrics"],
        validation_status,
        "NOT_NEEDED",
        metrics_status=legacy_quality["quality_metrics_status"],
    )
    v3 = calculate_quality_score_v3(
        final_validation_status=validation_status,
        opening_quality_metrics=opening_metrics,
        candidate_quality_metrics=quality_metrics,
        candidate_differentiation_metrics=differentiation_metrics,
    )
    ground_truth = create_ground_truth_record(
        candidate,
        candidate_reference=candidate_reference,
        source=source,
        reviewer_type="deterministic_fixture",
        created_at=created_at,
        notes="Deterministic fixture/rule assessment; no human review.",
    )
    warning_codes = [
        warning.get("code")
        for warning in opening_metrics.get("warnings", [])
        if isinstance(warning, dict) and isinstance(warning.get("code"), str)
    ]
    return {
        "candidate_reference": candidate_reference,
        "validation_status": validation_status,
        "validation_message": validation_message,
        "opening_quality_metrics": opening_metrics,
        "candidate_quality_metrics": quality_metrics,
        "candidate_differentiation_metrics": differentiation_metrics,
        "v2_score": v2.get("quality_score"),
        "v2_score_status": v2.get("quality_score_status"),
        "v3_score": v3.get("score_total"),
        "v3_score_status": v3.get("score_status"),
        "v3_score_gate": v3.get("score_gate"),
        "v3_score_warnings": v3.get("score_warnings", []),
        "opening_warning_codes": warning_codes,
        "ground_truth": ground_truth,
    }


def evaluate_pathological_fixtures() -> list[dict[str, Any]]:
    results = []
    for name, fixture in build_pathological_fixtures().items():
        result = evaluate_candidate(
            fixture["candidate"], candidate_reference=f"fixture:{name}"
        )
        result["fixture_name"] = name
        result["expected_label"] = fixture["expected_label"]
        result["expected_label_matches"] = (
            result["ground_truth"]["label"] == fixture["expected_label"]
        )
        results.append(result)
    return results


def build_manipulation_fixtures() -> list[dict[str, Any]]:
    base = archseed(
        [
            opening(1000, width=800, height=900),
            opening(3300, width=1200, height=1200),
            opening(6500, width=1600, height=1500, sill=700),
        ]
    )

    def changed(name: str, mutate: Any) -> dict[str, Any]:
        after = deepcopy(base)
        mutate(after["building"]["openings"])
        return {"case_name": name, "before": deepcopy(base), "after": after}

    return [
        changed("same_position", lambda rows: [row.update(offset_mm=1000) for row in rows]),
        changed("spacing_variance_to_zero", lambda rows: [rows[i].update(offset_mm=value) for i, value in enumerate((1000, 2800, 5000))]),
        changed("uniform_width", lambda rows: [row.update(width_mm=1000) for row in rows]),
        changed("uniform_height", lambda rows: [row.update(height_mm=1000, sill_height_mm=900) for row in rows]),
        changed("uniform_area", lambda rows: [row.update(width_mm=1000, height_mm=1000, sill_height_mm=900) for row in rows]),
        changed("add_duplicate", lambda rows: rows.append(deepcopy(rows[0]))),
        changed("add_overlap", lambda rows: rows.append(opening(1200, width=800, height=900))),
        changed("reduce_opening_count", lambda rows: rows.pop()),
        changed("increase_opening_count", lambda rows: rows.append(opening(8200, width=700, height=900))),
        changed("lower_variance_with_collision", lambda rows: [rows[i].update(offset_mm=value, width_mm=1000, height_mm=1000, sill_height_mm=900) for i, value in enumerate((1000, 1000, 1000))]),
    ]
