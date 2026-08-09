from __future__ import annotations

import math
import statistics
from typing import Any


QUALITY_SCORE_VERSION = "3.0"
SCORING_POLICY_ID = "archseed-policy3-spatial-quality"
SCORING_POLICY_VERSION = "3.0"
BREAKDOWN_SCHEMA_VERSION = "3"
SCORE_MAX = 100.0

SOURCE_METRIC_SCHEMA_VERSIONS = {
    "opening_quality_metrics": "1.0",
    "candidate_quality_metrics": "2.0",
    "candidate_differentiation_metrics": "1.0",
}

COMPONENT_WEIGHTS = {
    "position": 40.0,
    "spacing": 35.0,
    "dimension_dispersion": 25.0,
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _clamp_unit(value: float) -> float:
    return max(0.0, min(1.0, value))


def _metadata() -> dict[str, Any]:
    return {
        "quality_score_version": QUALITY_SCORE_VERSION,
        "scoring_policy_id": SCORING_POLICY_ID,
        "scoring_policy_version": SCORING_POLICY_VERSION,
        "breakdown_schema_version": BREAKDOWN_SCHEMA_VERSION,
        "score_policy_status": "SHADOW",
        "selection_eligible": False,
        "ranking_eligible": False,
        "quality_correctness_validated": False,
    }


def _result(
    status: str,
    *,
    source_versions: dict[str, Any],
    gate_reasons: list[str],
    warnings: list[str] | None = None,
    components: dict[str, Any] | None = None,
    total: float | None = None,
) -> dict[str, Any]:
    score_warnings = sorted(set(warnings or []))
    score_components = components or {}
    legacy_status = "COMPLETE" if status == "SCORED" else "NOT_CALCULATED"
    return {
        **_metadata(),
        "score_status": status,
        "score_total": total,
        "score_max": SCORE_MAX,
        "score_components": score_components,
        "score_gate": {
            "passed": status == "SCORED",
            "status": "PASSED" if status == "SCORED" else "FAILED",
            "reasons": gate_reasons,
            "required_component_weights": dict(COMPONENT_WEIGHTS),
            "missing_weight_redistribution": False,
            "completeness_required": True,
        },
        "score_warnings": score_warnings,
        "source_metric_schema_versions": source_versions,
        "repair_handling": "OUTSIDE_SCORE",
        "collision_handling": "WARNING_ONLY_DIAGNOSTIC",
        # Stable compatibility aliases for existing session readers.
        "quality_score": total,
        "quality_score_raw": total,
        "quality_score_status": legacy_status,
        "quality_score_breakdown": score_components,
        "quality_score_warnings": score_warnings,
    }


def _source_versions(
    opening_metrics: Any,
    quality_metrics: Any,
    differentiation_metrics: Any,
) -> dict[str, Any]:
    sources = {
        "opening_quality_metrics": opening_metrics,
        "candidate_quality_metrics": quality_metrics,
        "candidate_differentiation_metrics": differentiation_metrics,
    }
    fields = {
        "opening_quality_metrics": "opening_quality_metrics_schema_version",
        "candidate_quality_metrics": "candidate_quality_metrics_schema_version",
        "candidate_differentiation_metrics": (
            "candidate_differentiation_metrics_schema_version"
        ),
    }
    return {
        name: value.get(fields[name]) if isinstance(value, dict) else None
        for name, value in sources.items()
    }


def _component(
    *, name: str, source_field: str, raw_value: float, normalized: float
) -> dict[str, Any]:
    weight = COMPONENT_WEIGHTS[name]
    weighted_score = normalized * weight
    return {
        "component": name,
        "status": "COMPLETE",
        "source_field": source_field,
        "raw_value": raw_value,
        "normalized_value": normalized,
        "weight": weight,
        "max_points": weight,
        "weighted_score": weighted_score,
        "points": weighted_score,
    }


def calculate_quality_score_v3(
    *,
    final_validation_status: str,
    opening_quality_metrics: Any,
    candidate_quality_metrics: Any,
    candidate_differentiation_metrics: Any,
) -> dict[str, Any]:
    """Calculate the diagnostic Policy 3 shadow score without affecting selection."""
    source_versions = _source_versions(
        opening_quality_metrics,
        candidate_quality_metrics,
        candidate_differentiation_metrics,
    )
    if final_validation_status != "VALID":
        return _result(
            "NOT_SCORED_INVALID",
            source_versions=source_versions,
            gate_reasons=["Candidate final validation status is not VALID."],
        )

    sources = (
        opening_quality_metrics,
        candidate_quality_metrics,
        candidate_differentiation_metrics,
    )
    if any(not isinstance(source, dict) or not source for source in sources):
        return _result(
            "NOT_SCORED_METRICS_UNAVAILABLE",
            source_versions=source_versions,
            gate_reasons=["One or more required Metric documents are unavailable."],
        )

    version_mismatches = [
        f"{name} requires schema {expected}, observed {source_versions[name]!r}."
        for name, expected in SOURCE_METRIC_SCHEMA_VERSIONS.items()
        if source_versions[name] != expected
    ]
    if version_mismatches:
        return _result(
            "NOT_SCORED_UNSUPPORTED",
            source_versions=source_versions,
            gate_reasons=version_mismatches,
        )

    differentiation_status = candidate_differentiation_metrics.get(
        "calculation_status"
    )
    quality_status = candidate_quality_metrics.get("calculation_status")
    unavailable_statuses = [
        name
        for name, status in (
            ("candidate_quality_metrics", quality_status),
            ("candidate_differentiation_metrics", differentiation_status),
        )
        if status not in {"COMPLETE", "PARTIAL"}
    ]
    if unavailable_statuses:
        return _result(
            "NOT_SCORED_METRICS_UNAVAILABLE",
            source_versions=source_versions,
            gate_reasons=[
                "Required Metric status is neither COMPLETE nor PARTIAL: "
                + ", ".join(unavailable_statuses)
            ],
        )

    assignment = candidate_quality_metrics.get("opening_assignment")
    completeness_fields = (
        "opening_geometry_completeness_ratio",
        "wall_assignment_coverage_ratio",
        "level_reference_coverage_ratio",
    )
    completeness_values = (
        {field: _finite(assignment.get(field)) for field in completeness_fields}
        if isinstance(assignment, dict)
        else {field: None for field in completeness_fields}
    )
    incomplete = [
        field
        for field, value in completeness_values.items()
        if value is None or value != 1.0
    ]
    if incomplete:
        return _result(
            "NOT_SCORED_INCOMPLETE",
            source_versions=source_versions,
            gate_reasons=[
                "Completeness gate failed for: " + ", ".join(sorted(incomplete))
            ],
        )

    components = candidate_differentiation_metrics.get("components")
    if not isinstance(components, dict):
        return _result(
            "NOT_SCORED_METRICS_UNAVAILABLE",
            source_versions=source_versions,
            gate_reasons=["Differentiation Metric components are unavailable."],
        )

    position = components.get("position")
    spacing = components.get("spacing")
    dimensions = components.get("dimensions")
    component_docs = {
        "position": position,
        "spacing": spacing,
        "dimension_dispersion": dimensions,
    }
    incomplete_components = [
        name
        for name, value in component_docs.items()
        if not isinstance(value, dict) or value.get("calculation_status") != "COMPLETE"
    ]
    if incomplete_components:
        return _result(
            "NOT_SCORED_INCOMPLETE",
            source_versions=source_versions,
            gate_reasons=[
                "Required components are not COMPLETE: "
                + ", ".join(sorted(incomplete_components))
            ],
        )

    position_raw = _finite(position.get("normalized_center_position_variance"))
    spacing_raw = _finite(spacing.get("normalized_gap_variance"))
    dimension_fields = (
        "width_coefficient_of_variation",
        "height_coefficient_of_variation",
        "area_coefficient_of_variation",
    )
    dimension_values = [_finite(dimensions.get(field)) for field in dimension_fields]
    missing_fields = []
    if position_raw is None:
        missing_fields.append("position.normalized_center_position_variance")
    if spacing_raw is None:
        missing_fields.append("spacing.normalized_gap_variance")
    missing_fields.extend(
        f"dimensions.{field}"
        for field, value in zip(dimension_fields, dimension_values)
        if value is None
    )
    if missing_fields:
        return _result(
            "NOT_SCORED_METRICS_UNAVAILABLE",
            source_versions=source_versions,
            gate_reasons=[
                "Required finite source fields are unavailable: "
                + ", ".join(sorted(missing_fields))
            ],
        )

    negative_fields = []
    if position_raw is not None and position_raw < 0:
        negative_fields.append("position.normalized_center_position_variance")
    if spacing_raw is not None and spacing_raw < 0:
        negative_fields.append("spacing.normalized_gap_variance")
    negative_fields.extend(
        f"dimensions.{field}"
        for field, value in zip(dimension_fields, dimension_values)
        if value is not None and value < 0
    )
    if negative_fields:
        return _result(
            "NOT_SCORED_UNSUPPORTED",
            source_versions=source_versions,
            gate_reasons=[
                "Required variance/CV fields must be non-negative: "
                + ", ".join(sorted(negative_fields))
            ],
        )

    assert position_raw is not None and spacing_raw is not None
    dimension_raw = statistics.fmean(
        value for value in dimension_values if value is not None
    )
    normalized = {
        "position": _clamp_unit(math.exp(-10.0 * position_raw)),
        "spacing": _clamp_unit(math.exp(-10.0 * spacing_raw)),
        "dimension_dispersion": _clamp_unit(math.exp(-dimension_raw)),
    }
    score_components = {
        "position": _component(
            name="position",
            source_field="normalized_center_position_variance",
            raw_value=position_raw,
            normalized=normalized["position"],
        ),
        "spacing": _component(
            name="spacing",
            source_field="normalized_gap_variance",
            raw_value=spacing_raw,
            normalized=normalized["spacing"],
        ),
        "dimension_dispersion": _component(
            name="dimension_dispersion",
            source_field=(
                "mean(width_coefficient_of_variation, "
                "height_coefficient_of_variation, area_coefficient_of_variation)"
            ),
            raw_value=dimension_raw,
            normalized=normalized["dimension_dispersion"],
        ),
    }
    total = round(
        sum(component["weighted_score"] for component in score_components.values()),
        6,
    )

    warnings: list[str] = []
    if candidate_differentiation_metrics.get("calculation_status") == "PARTIAL":
        warnings.append(
            "Optional differentiation Metrics are PARTIAL; required score "
            "inputs are complete."
        )
    collision = components.get("collision_normalization")
    collision_severity = (
        _finite(collision.get("collision_severity_index_diagnostic"))
        if isinstance(collision, dict)
        else None
    )
    if collision_severity is not None and collision_severity > 0:
        warnings.append(
            "Collision diagnostic is non-zero; it is warning-only and did "
            "not change the score."
        )

    return _result(
        "SCORED",
        source_versions=source_versions,
        gate_reasons=[
            "Candidate is VALID, completeness passed, and all required "
            "inputs are finite."
        ],
        warnings=warnings,
        components=score_components,
        total=total,
    )
