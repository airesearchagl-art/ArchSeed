from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

try:
    from tools.candidate_differentiation_metrics import (
        calculate_candidate_differentiation_metrics,
    )
    from tools.candidate_fingerprint import calculate_candidate_fingerprints
    from tools.candidate_opening_quality import (
        calculate_opening_quality_metrics,
    )
    from tools.candidate_policy3_metrics import (
        calculate_policy3_foundation_metrics,
    )
    from tools.candidate_quality import calculate_candidate_quality
    from tools.candidate_quality_score import calculate_quality_score
    from tools.candidate_quality_score_v3 import calculate_quality_score_v3
    from tools.generate_with_lmstudio import (
        DEFAULT_TIMEOUT_SECONDS,
        MAX_REPAIR_ATTEMPTS,
        JSONExtractionError,
        LMStudioGenerationError,
        generate_with_lmstudio,
        utc_now,
        write_json,
    )
    from tools.preview_llm_prompt import DEFAULT_CONFIG_PATH
    from tools.print_sketchup_import_command import build_import_command
    from tools.validate_archseed import ValidationError
    from tools.validate_llm_config import (
        ConfigValidationError,
        load_json,
        parse_local_base_url,
        validate_llm_config,
    )
except ModuleNotFoundError:
    from candidate_differentiation_metrics import (
        calculate_candidate_differentiation_metrics,
    )
    from candidate_fingerprint import calculate_candidate_fingerprints
    from candidate_opening_quality import calculate_opening_quality_metrics
    from candidate_policy3_metrics import calculate_policy3_foundation_metrics
    from candidate_quality import calculate_candidate_quality
    from candidate_quality_score import calculate_quality_score
    from candidate_quality_score_v3 import calculate_quality_score_v3
    from generate_with_lmstudio import (
        DEFAULT_TIMEOUT_SECONDS,
        MAX_REPAIR_ATTEMPTS,
        JSONExtractionError,
        LMStudioGenerationError,
        generate_with_lmstudio,
        utc_now,
        write_json,
    )
    from preview_llm_prompt import DEFAULT_CONFIG_PATH
    from print_sketchup_import_command import build_import_command
    from validate_archseed import ValidationError
    from validate_llm_config import (
        ConfigValidationError,
        load_json,
        parse_local_base_url,
        validate_llm_config,
    )


DEFAULT_CANDIDATE_COUNT = 3
MIN_CANDIDATE_COUNT = 1
MAX_CANDIDATE_COUNT = 5
DEFAULT_OUTPUT_ROOT = Path("generated") / "candidates"
DEFAULT_SESSION_ROOT = Path("draft_sessions")
GENERATION_METADATA_SCHEMA_VERSION = "1.0"
SEED_STRATEGIES = ("server-default", "fixed", "increment", "explicit-list")
VARIATION_STRATEGIES = ("identical", "candidate-index", "variation-axis")
SCORE_POLICIES = ("v2", "v3")
VARIATION_AXES = (
    "balanced distribution across available exterior walls",
    "asymmetric opening placement",
    "varied opening widths and heights",
    "varied spacing between openings",
    "alternate wall allocation while preserving the requested opening types",
)


class CandidateGenerationError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        session: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.session = session


def candidate_count(value: str) -> int:
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("count must be an integer") from exc
    if not MIN_CANDIDATE_COUNT <= count <= MAX_CANDIDATE_COUNT:
        raise argparse.ArgumentTypeError(
            f"count must be between {MIN_CANDIDATE_COUNT} and "
            f"{MAX_CANDIDATE_COUNT}"
        )
    return count


def parse_seed_list(value: str) -> list[int]:
    try:
        seeds = [int(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("seed list must contain integers") from exc
    if not seeds:
        raise argparse.ArgumentTypeError("seed list must not be empty")
    return seeds


def candidate_seed(
    index: int,
    *,
    strategy: str,
    base_seed: int | None,
    seed_list: list[int] | None,
) -> int | None:
    if strategy == "server-default":
        return None
    if strategy == "fixed":
        if base_seed is None:
            raise CandidateGenerationError("fixed seed strategy requires --seed.")
        return base_seed
    if strategy == "increment":
        if base_seed is None:
            raise CandidateGenerationError("increment seed strategy requires --seed.")
        return base_seed + index - 1
    if strategy == "explicit-list":
        if not seed_list or index > len(seed_list):
            raise CandidateGenerationError(
                "explicit-list seed strategy requires one --seed-list value per candidate."
            )
        return seed_list[index - 1]
    raise CandidateGenerationError(f"unsupported seed strategy: {strategy}")


def candidate_prompt_suffix(index: int, count: int, strategy: str) -> str | None:
    if strategy == "identical":
        return None
    if strategy == "candidate-index":
        return (
            f"Generate candidate {index} of {count}. Produce a distinct valid "
            "geometry arrangement while preserving the user's requested building intent."
        )
    if strategy == "variation-axis":
        axis = VARIATION_AXES[(index - 1) % len(VARIATION_AXES)]
        return (
            f"Generate candidate {index} of {count}. Emphasize {axis}. Preserve "
            "the user's requested building intent and return valid ArchSeed JSON."
        )
    raise CandidateGenerationError(f"unsupported variation strategy: {strategy}")


def make_run_id() -> str:
    timestamp = utc_now().replace("-", "").replace(":", "")
    return f"{timestamp}-{uuid4().hex[:8]}"


def select_best_candidate(
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str]:
    valid_candidates = [
        candidate
        for candidate in candidates
        if candidate.get("final_validation_status") == "VALID"
    ]
    if not valid_candidates:
        return None, "No candidate finished with VALID ArchSeed JSON."

    selected = min(
        valid_candidates,
        key=lambda candidate: (
            candidate.get("repair_status") == "SUCCEEDED",
            int(candidate["candidate_index"]),
        ),
    )
    if selected.get("repair_status") == "SUCCEEDED":
        reason = (
            "Selected the earliest VALID candidate after repair because no "
            "earlier unrepaired VALID candidate ranked higher."
        )
    else:
        reason = (
            "Selected the earliest candidate that was VALID without repair; "
            "unrepaired VALID candidates rank above repaired candidates."
        )
    return selected, reason


def _load_candidate_session(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CandidateGenerationError(
            f"Candidate session could not be read: {path}"
        ) from exc
    if not isinstance(value, dict):
        raise CandidateGenerationError(
            f"Candidate session is not a JSON object: {path}"
        )
    return value


def _candidate_record(
    index: int,
    candidate_path: Path,
    session: dict[str, Any],
) -> dict[str, Any]:
    repair_status = str(session.get("repair_status", "NOT_APPLICABLE"))
    validation_status = str(session.get("validation_status", "INVALID"))
    if repair_status == "SUCCEEDED":
        validation_status = "INVALID"
    return {
        "candidate_index": index,
        "json_path": candidate_path.expanduser().resolve().as_posix(),
        "validation_status": validation_status,
        "validation_message": str(session.get("validation_message", "")),
        "repair_attempts": int(session.get("repair_attempts", 0)),
        "repair_status": repair_status,
        "repair_messages": list(session.get("repair_messages", [])),
        "final_validation_status": str(
            session.get("final_validation_status", validation_status)
        ),
    }


def _add_quality_metrics(record: dict[str, Any], candidate_path: Path) -> None:
    final_status = str(record["final_validation_status"])
    candidate_json: dict[str, Any] | None = None
    warnings: list[str] = []
    if final_status == "VALID":
        try:
            loaded = json.loads(candidate_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                candidate_json = loaded
            else:
                warnings.append("Candidate JSON root is not an object.")
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"Candidate JSON could not be read for metrics: {exc}")

    quality = calculate_candidate_quality(
        candidate_json,
        repaired=record.get("repair_status") == "SUCCEEDED",
        validation_status=final_status,
    )
    if warnings:
        quality["quality_metrics_status"] = "PARTIAL"
        quality["quality_metrics_warnings"] = [
            *warnings,
            *quality["quality_metrics_warnings"],
        ]
    record.update(quality)
    record["opening_quality_metrics"] = calculate_opening_quality_metrics(
        candidate_json,
        validation_status=final_status,
    )
    record["candidate_quality_metrics"] = (
        calculate_policy3_foundation_metrics(
            candidate_json,
            validation_status=final_status,
        )
    )
    record["candidate_differentiation_metrics"] = (
        calculate_candidate_differentiation_metrics(
            candidate_json,
            validation_status=final_status,
        )
    )
    record["candidate_fingerprints"] = calculate_candidate_fingerprints(
        candidate_json,
        validation_status=final_status,
    )


def _add_quality_score(record: dict[str, Any], *, score_policy: str = "v2") -> None:
    if score_policy == "v2":
        score = calculate_quality_score(
            record.get("quality_metrics"),
            str(record.get("final_validation_status", "INVALID")),
            str(record.get("repair_status", "NOT_APPLICABLE")),
            metrics_status=str(
                record.get("quality_metrics_status", "NOT_CALCULATED")
            ),
        )
    elif score_policy == "v3":
        score = calculate_quality_score_v3(
            final_validation_status=str(
                record.get("final_validation_status", "INVALID")
            ),
            opening_quality_metrics=record.get("opening_quality_metrics"),
            candidate_quality_metrics=record.get("candidate_quality_metrics"),
            candidate_differentiation_metrics=record.get(
                "candidate_differentiation_metrics"
            ),
        )
    else:
        raise CandidateGenerationError(f"unsupported score policy: {score_policy}")
    record.update(score)


def generate_candidates(
    description: str,
    *,
    count: int = DEFAULT_CANDIDATE_COUNT,
    repair_attempts: int = 0,
    config_path: Path = DEFAULT_CONFIG_PATH,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    session_root: Path = DEFAULT_SESSION_ROOT,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    model_override: str | None = None,
    prompt_id: str | None = None,
    run_id: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    seed: int | None = None,
    seed_strategy: str = "server-default",
    seed_list: list[int] | None = None,
    candidate_variation_strategy: str = "identical",
    generation_condition_id: str | None = None,
    experiment_pair_id: str | None = None,
    score_policy: str = "v2",
) -> dict[str, Any]:
    if not MIN_CANDIDATE_COUNT <= count <= MAX_CANDIDATE_COUNT:
        raise CandidateGenerationError(
            f"count must be between {MIN_CANDIDATE_COUNT} and "
            f"{MAX_CANDIDATE_COUNT}."
        )
    if not 0 <= repair_attempts <= MAX_REPAIR_ATTEMPTS:
        raise CandidateGenerationError(
            f"repair_attempts must be between 0 and {MAX_REPAIR_ATTEMPTS}."
        )
    if seed_strategy not in SEED_STRATEGIES:
        raise CandidateGenerationError(f"unsupported seed strategy: {seed_strategy}")
    if candidate_variation_strategy not in VARIATION_STRATEGIES:
        raise CandidateGenerationError(
            f"unsupported variation strategy: {candidate_variation_strategy}"
        )
    if score_policy not in SCORE_POLICIES:
        raise CandidateGenerationError(f"unsupported score policy: {score_policy}")
    if temperature is not None and not 0 <= temperature <= 2:
        raise CandidateGenerationError("temperature must be from 0 to 2.")
    if top_p is not None and not 0 < top_p <= 1:
        raise CandidateGenerationError("top_p must be greater than 0 and at most 1.")
    if seed_strategy == "explicit-list" and len(seed_list or []) != count:
        raise CandidateGenerationError(
            "explicit-list seed strategy requires exactly one seed per candidate."
        )

    validated_config = validate_llm_config(load_json(config_path))
    parse_local_base_url(validated_config["base_url"])

    active_run_id = run_id or make_run_id()
    run_directory = output_root / active_run_id
    aggregate_session_path = session_root / f"{active_run_id}.candidates.session.json"
    candidates: list[dict[str, Any]] = []

    for index in range(1, count + 1):
        candidate_path = run_directory / f"candidate_{index:02d}.v0.1.json"
        temporary_session_path = run_directory / f".candidate_{index:02d}.session.json"
        generation_error: Exception | None = None
        active_seed = candidate_seed(
            index,
            strategy=seed_strategy,
            base_seed=seed,
            seed_list=seed_list,
        )
        prompt_suffix = candidate_prompt_suffix(
            index,
            count,
            candidate_variation_strategy,
        )
        try:
            generate_with_lmstudio(
                description,
                config_path=config_path,
                output_json=candidate_path,
                output_session=temporary_session_path,
                timeout=timeout,
                model_override=model_override,
                repair_attempts=repair_attempts,
                temperature_override=temperature,
                top_p=top_p,
                seed=active_seed,
                prompt_suffix=prompt_suffix,
            )
        except (
            OSError,
            json.JSONDecodeError,
            ValidationError,
            LMStudioGenerationError,
            JSONExtractionError,
        ) as exc:
            generation_error = exc

        if temporary_session_path.is_file():
            candidate_session = _load_candidate_session(temporary_session_path)
            temporary_session_path.unlink()
        else:
            candidate_session = {
                "validation_status": "INVALID",
                "validation_message": f"INVALID: {generation_error}",
                "repair_attempts": 0,
                "repair_status": "NOT_APPLICABLE",
                "repair_messages": [],
                "final_validation_status": "INVALID",
            }
        candidate_record = _candidate_record(index, candidate_path, candidate_session)
        candidate_record["generation_outcome"] = (
            "completed" if generation_error is None else "failed"
        )
        candidate_record["generation_error_category"] = (
            type(generation_error).__name__ if generation_error is not None else None
        )
        candidate_record["generation_request_metadata"] = candidate_session.get(
            "generation_request_metadata", {}
        )
        _add_quality_metrics(candidate_record, candidate_path)
        _add_quality_score(candidate_record, score_policy=score_policy)
        candidates.append(candidate_record)

    selected, selection_reason = select_best_candidate(candidates)
    best_candidate_path = run_directory / "best_candidate.v0.1.json"
    import_command = ""
    selected_candidate_path: str | None = None
    if selected is not None:
        selected_path = Path(selected["json_path"])
        selected_json = json.loads(selected_path.read_text(encoding="utf-8"))
        write_json(best_candidate_path, selected_json)
        selected_candidate_path = selected["json_path"]
        import_command = build_import_command(best_candidate_path)

    generated_at = utc_now()
    generation_metadata = {
        "generation_metadata_schema_version": GENERATION_METADATA_SCHEMA_VERSION,
        "endpoint_scope": "lmstudio_local_only",
        "candidate_count": count,
        "repair_attempts": repair_attempts,
        "temperature": (
            temperature if temperature is not None else validated_config.get("temperature")
        ),
        "temperature_source": "cli_override" if temperature is not None else "config",
        "top_p": top_p,
        "top_p_source": "cli_override" if top_p is not None else "server_default",
        "seed_strategy": seed_strategy,
        "base_seed": seed,
        "explicit_seed_count": len(seed_list or []),
        "seed_formula": (
            "candidate_seed = base_seed + candidate_index - 1"
            if seed_strategy == "increment"
            else None
        ),
        "candidate_variation_strategy": candidate_variation_strategy,
        "generation_condition_id": generation_condition_id,
        "experiment_pair_id": experiment_pair_id,
        "generated_at": generated_at,
        "max_output_tokens": validated_config.get("max_output_tokens"),
        "max_output_tokens_source": "config",
        "response_format": None,
        "top_k": None,
        "min_p": None,
        "repeat_penalty": None,
        "stop": None,
        "unsent_parameter_source": "server_default",
    }
    session = {
        "user_prompt": description,
        "prompt_id": prompt_id,
        "model_id": model_override or validated_config.get("model") or "auto",
        "generation_settings": {
            "candidate_count": count,
            "repair_attempts": repair_attempts,
            "temperature": validated_config.get("temperature"),
            "max_output_tokens": validated_config.get("max_output_tokens"),
        },
        "generation_metadata": generation_metadata,
        "score_policy": score_policy,
        "generator_mode": "lmstudio_local_multiple_candidates",
        "candidate_count": count,
        "candidates": candidates,
        "selected_candidate": selected_candidate_path,
        "selection_reason": selection_reason,
        "best_candidate_json_path": (
            best_candidate_path.expanduser().resolve().as_posix()
            if selected is not None
            else None
        ),
        "sketchup_import_command": import_command,
        "created_at": generated_at,
        "notes": (
            "Candidates were generated and evaluated with the configured local "
            "LM Studio server. Architectural quality still requires visual review."
        ),
    }
    write_json(aggregate_session_path, session)
    session["session_path"] = aggregate_session_path.expanduser().resolve().as_posix()

    if selected is None:
        raise CandidateGenerationError(selection_reason, session=session)
    return session


def summarize_candidate_differentiation_metrics(metrics: Any) -> dict[str, Any]:
    if not isinstance(metrics, dict):
        return {}
    components = metrics.get("components")
    if not isinstance(components, dict):
        components = {}

    def component(name: str) -> dict[str, Any]:
        value = components.get(name)
        return value if isinstance(value, dict) else {}

    position = component("position")
    spacing = component("spacing")
    dimensions = component("dimensions")
    coverage = component("wall_coverage")
    collision = component("collision_normalization")
    vertical = component("vertical_placement")
    warnings = metrics.get("warnings")
    return {
        "candidate_differentiation_metrics_schema_version": metrics.get(
            "candidate_differentiation_metrics_schema_version"
        ),
        "calculation_status": metrics.get("calculation_status"),
        "components": {
            "position": {
                "calculation_status": position.get("calculation_status"),
                "normalized_center_position_variance": position.get(
                    "normalized_center_position_variance"
                ),
            },
            "spacing": {
                "calculation_status": spacing.get("calculation_status"),
                "normalized_gap_mean": spacing.get("normalized_gap_mean"),
                "normalized_gap_variance": spacing.get(
                    "normalized_gap_variance"
                ),
            },
            "dimensions": {
                "calculation_status": dimensions.get("calculation_status"),
                "width_coefficient_of_variation": dimensions.get(
                    "width_coefficient_of_variation"
                ),
                "height_coefficient_of_variation": dimensions.get(
                    "height_coefficient_of_variation"
                ),
            },
            "vertical_placement": {
                "calculation_status": vertical.get("calculation_status"),
            },
            "wall_coverage": {
                "calculation_status": coverage.get("calculation_status"),
                "coverage_variance": coverage.get("coverage_variance"),
            },
            "collision_normalization": {
                "calculation_status": collision.get("calculation_status"),
                "overlap_area_to_total_opening_area_ratio": collision.get(
                    "overlap_area_to_total_opening_area_ratio"
                ),
                "overlap_pair_ratio": collision.get("overlap_pair_ratio"),
                "duplicate_pair_ratio": collision.get("duplicate_pair_ratio"),
                "affected_opening_ratio": collision.get(
                    "affected_opening_ratio"
                ),
            },
        },
        "warning_count": len(warnings) if isinstance(warnings, list) else 0,
    }


def build_candidate_summary(session: dict[str, Any]) -> dict[str, Any]:
    selected_candidate = session.get("selected_candidate")
    candidates = []
    for candidate in session.get("candidates", []):
        json_path = candidate.get("json_path")
        candidates.append(
            {
                "candidate_index": candidate.get("candidate_index"),
                "validation_status": candidate.get("validation_status"),
                "repair_status": candidate.get("repair_status"),
                "final_validation_status": candidate.get(
                    "final_validation_status"
                ),
                "selected": json_path == selected_candidate,
                "json_path": json_path,
                "quality_metrics": candidate.get("quality_metrics", {}),
                "quality_metrics_status": candidate.get(
                    "quality_metrics_status", "NOT_CALCULATED"
                ),
                "quality_metrics_warnings": candidate.get(
                    "quality_metrics_warnings", []
                ),
                "opening_quality_metrics": candidate.get(
                    "opening_quality_metrics", {}
                ),
                "candidate_quality_metrics": candidate.get(
                    "candidate_quality_metrics", {}
                ),
                "candidate_differentiation_metrics": (
                    summarize_candidate_differentiation_metrics(
                        candidate.get("candidate_differentiation_metrics")
                    )
                ),
                "candidate_fingerprints": candidate.get(
                    "candidate_fingerprints", {}
                ),
                "generation_request_metadata": candidate.get(
                    "generation_request_metadata", {}
                ),
                "quality_score": candidate.get("quality_score"),
                "quality_score_raw": candidate.get("quality_score_raw"),
                "quality_score_status": candidate.get(
                    "quality_score_status", "NOT_CALCULATED"
                ),
                "quality_score_breakdown": candidate.get(
                    "quality_score_breakdown", {}
                ),
                "quality_score_warnings": candidate.get(
                    "quality_score_warnings", []
                ),
                "score_status": candidate.get("score_status"),
                "score_total": candidate.get("score_total"),
                "score_max": candidate.get("score_max"),
                "score_components": candidate.get("score_components", {}),
                "score_gate": candidate.get("score_gate", {}),
                "score_warnings": candidate.get("score_warnings", []),
                "source_metric_schema_versions": candidate.get(
                    "source_metric_schema_versions", {}
                ),
                "score_policy_status": candidate.get("score_policy_status"),
                "selection_eligible": candidate.get("selection_eligible"),
                "ranking_eligible": candidate.get("ranking_eligible"),
                "quality_correctness_validated": candidate.get(
                    "quality_correctness_validated"
                ),
                "quality_score_version": candidate.get(
                    "quality_score_version"
                ),
                "scoring_policy_id": candidate.get("scoring_policy_id"),
                "scoring_policy_version": candidate.get(
                    "scoring_policy_version"
                ),
                "breakdown_schema_version": candidate.get(
                    "breakdown_schema_version"
                ),
            }
        )
    selected_record = next(
        (
            candidate
            for candidate in candidates
            if candidate.get("selected")
        ),
        None,
    )
    scored = [
        candidate
        for candidate in candidates
        if isinstance(candidate.get("score_total"), (int, float))
        and not isinstance(candidate.get("score_total"), bool)
    ]
    highest_score = max(
        (float(candidate["score_total"]) for candidate in scored),
        default=None,
    )
    highest = [
        candidate
        for candidate in scored
        if float(candidate["score_total"]) == highest_score
    ]
    selected_index = (
        selected_record.get("candidate_index") if selected_record else None
    )
    highest_indexes = [candidate.get("candidate_index") for candidate in highest]
    return {
        "prompt_id": session.get("prompt_id"),
        "model_id": session.get("model_id"),
        "generation_settings": session.get("generation_settings", {}),
        "generation_metadata": session.get("generation_metadata", {}),
        "candidate_count": session.get("candidate_count", len(candidates)),
        "candidates": candidates,
        "selected_candidate": selected_candidate,
        "selection_reason": session.get("selection_reason", ""),
        "best_candidate_json_path": session.get("best_candidate_json_path"),
        "sketchup_import_command": session.get("sketchup_import_command", ""),
        "selected_quality_score": (
            selected_record.get("quality_score") if selected_record else None
        ),
        "selected_quality_score_version": (
            selected_record.get("quality_score_version")
            if selected_record
            else None
        ),
        "score_selection_observation": {
            "quality_score_used_for_selection": "no",
            "selected_candidate_index": selected_index,
            "highest_score": highest_score,
            "highest_score_candidate_index": (
                highest_indexes[0] if highest_indexes else None
            ),
            "highest_score_candidate_indexes": highest_indexes,
            "highest_score_tie_count": len(highest),
            "score_tie_count": len(highest),
            "selected_is_highest_score": (
                selected_index in highest_indexes if selected_index is not None else None
            ),
        },
    }


def format_candidate_summary(summary: dict[str, Any]) -> str:
    lines = ["CANDIDATE SUMMARY"]
    for candidate in summary["candidates"]:
        metrics = candidate.get("quality_metrics", {})
        opening_metrics = candidate.get("opening_quality_metrics", {})
        policy3_metrics = candidate.get("candidate_quality_metrics", {})
        differentiation = candidate.get("candidate_differentiation_metrics", {})
        fingerprints = candidate.get("candidate_fingerprints", {})
        differentiation_components = differentiation.get("components", {})
        footprint_metrics = policy3_metrics.get("footprint", {})
        assignment_metrics = policy3_metrics.get("opening_assignment", {})
        distribution = opening_metrics.get("distribution", {})
        collision = opening_metrics.get("collision", {})
        lines.extend(
            [
                f"Candidate {int(candidate['candidate_index']):02d}",
                f"  validation_status: {candidate['validation_status']}",
                f"  repair_status: {candidate['repair_status']}",
                (
                    "  final_validation_status: "
                    f"{candidate['final_validation_status']}"
                ),
                f"  repaired: {metrics.get('repaired')}",
                (
                    "  quality_metrics_status: "
                    f"{candidate.get('quality_metrics_status')}"
                ),
                f"  footprint_area: {metrics.get('footprint_area')}",
                f"  aspect_ratio: {metrics.get('aspect_ratio')}",
                f"  door_count: {metrics.get('door_count')}",
                f"  window_count: {metrics.get('window_count')}",
                (
                    "  opening_to_wall_area_ratio: "
                    f"{metrics.get('opening_to_wall_area_ratio')}"
                ),
                (
                    "  opening_quality_status: "
                    f"{opening_metrics.get('calculation_status')}"
                ),
                (
                    "  candidate_quality_metrics_status: "
                    f"{policy3_metrics.get('calculation_status')}"
                ),
                (
                    "  normalized_compactness: "
                    f"{footprint_metrics.get('normalized_compactness')}"
                ),
                (
                    "  opening_geometry_completeness_ratio: "
                    f"{assignment_metrics.get('opening_geometry_completeness_ratio')}"
                ),
                (
                    "  wall_assignment_coverage_ratio: "
                    f"{assignment_metrics.get('wall_assignment_coverage_ratio')}"
                ),
                (
                    "  differentiation_metrics_status: "
                    f"{differentiation.get('calculation_status')}"
                ),
                (
                    "  normalized_center_position_variance: "
                    f"{differentiation_components.get('position', {}).get('normalized_center_position_variance')}"
                ),
                (
                    "  normalized_gap_variance: "
                    f"{differentiation_components.get('spacing', {}).get('normalized_gap_variance')}"
                ),
                (
                    "  width_coefficient_of_variation: "
                    f"{differentiation_components.get('dimensions', {}).get('width_coefficient_of_variation')}"
                ),
                (
                    "  maximum_wall_concentration_ratio: "
                    f"{distribution.get('maximum_wall_concentration_ratio')}"
                ),
                (
                    "  normalized_shannon_entropy: "
                    f"{distribution.get('normalized_shannon_entropy')}"
                ),
                (
                    "  exact_duplicate_pair_count: "
                    f"{collision.get('exact_duplicate_pair_count')}"
                ),
                (
                    "  overlapping_pair_count: "
                    f"{collision.get('overlapping_pair_count')}"
                ),
                (
                    "  maximum_overlap_ratio: "
                    f"{collision.get('maximum_overlap_ratio')}"
                ),
                (
                    "  opening_quality_warning_count: "
                    f"{len(opening_metrics.get('warnings', []))}"
                ),
                f"  quality_score: {candidate.get('quality_score')}",
                (
                    "  quality_score_status: "
                    f"{candidate.get('quality_score_status')}"
                ),
                (
                    "  quality_score_version: "
                    f"{candidate.get('quality_score_version') or 'unversioned'}"
                ),
                (
                    "  raw_fingerprint: "
                    f"{fingerprints.get('raw_fingerprint')}"
                ),
                (
                    "  structural_fingerprint: "
                    f"{fingerprints.get('structural_fingerprint')}"
                ),
                (
                    "  coarse_fingerprint: "
                    f"{fingerprints.get('coarse_fingerprint')}"
                ),
                (
                    "  scoring_policy: "
                    f"{candidate.get('scoring_policy_id') or 'unversioned'}"
                    f"@{candidate.get('scoring_policy_version') or 'unversioned'}"
                ),
                (
                    "  quality_score_components: "
                    + ", ".join(
                        f"{name}={component.get('points')}/"
                        f"{component.get('max_points')}"
                        for name, component in candidate.get(
                            "quality_score_breakdown", {}
                        ).items()
                        if isinstance(component, dict)
                    )
                ),
                f"  selected: {'yes' if candidate['selected'] else 'no'}",
                f"  json_path: {candidate['json_path']}",
            ]
        )
    observation = summary.get("score_selection_observation", {})
    lines.extend(
        [
            "BEST CANDIDATE",
            f"  selected_candidate: {summary['selected_candidate']}",
            f"  selection_reason: {summary['selection_reason']}",
            f"  quality_score: {summary.get('selected_quality_score')}",
            (
                "  quality_score_version: "
                f"{summary.get('selected_quality_score_version') or 'unversioned'}"
            ),
            "  quality_score_used_for_selection: no",
            (
                "  highest_policy_score: "
                f"{observation.get('highest_score')}"
            ),
            (
                "  highest_policy_score_candidate_indexes: "
                f"{observation.get('highest_score_candidate_indexes', [])}"
            ),
            (
                "  selected_is_highest_policy_score: "
                f"{observation.get('selected_is_highest_score')}"
            ),
            (
                "  sketchup_import_command: "
                f"{summary['sketchup_import_command']}"
            ),
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate, compare, and select local LM Studio ArchSeed candidates."
    )
    parser.add_argument("description", help="Short building description.")
    parser.add_argument(
        "--count",
        type=candidate_count,
        default=DEFAULT_CANDIDATE_COUNT,
        help="Number of candidates to generate (1-5; default: 3).",
    )
    parser.add_argument(
        "--repair-attempts",
        type=int,
        default=0,
        help="Repair attempts per invalid candidate (0-3; default: 0).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Local-only LLM config JSON path.",
    )
    parser.add_argument(
        "--model",
        help="Optional local LM Studio model id override.",
    )
    parser.add_argument(
        "--prompt-id",
        help="Optional anonymous prompt identifier stored in session metadata.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        help="Initial generation temperature override (0-2; default: config value).",
    )
    parser.add_argument(
        "--top-p",
        type=float,
        help="Initial generation top_p override (greater than 0 through 1).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        help="Base seed used by fixed or increment seed strategies.",
    )
    parser.add_argument(
        "--seed-strategy",
        choices=SEED_STRATEGIES,
        default="server-default",
        help="Seed strategy (default: server-default, which sends no seed).",
    )
    parser.add_argument(
        "--seed-list",
        type=parse_seed_list,
        help="Comma-separated integer seeds for explicit-list strategy.",
    )
    parser.add_argument(
        "--candidate-variation-strategy",
        choices=VARIATION_STRATEGIES,
        default="identical",
        help="Prompt variation strategy (default: identical).",
    )
    parser.add_argument(
        "--generation-condition-id",
        help="Stable experiment condition identifier stored in generation metadata.",
    )
    parser.add_argument(
        "--experiment-pair-id",
        help="Stable paired-comparison identifier stored in generation metadata.",
    )
    parser.add_argument(
        "--score-policy",
        choices=SCORE_POLICIES,
        default="v2",
        help="Score policy saved per candidate (default: production v2; v3 is shadow).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Local server timeout in seconds for each candidate.",
    )
    parser.add_argument(
        "--summary-json",
        type=Path,
        help="Optional human-readable candidate comparison JSON output path.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 <= args.repair_attempts <= MAX_REPAIR_ATTEMPTS:
        print(
            f"INVALID: --repair-attempts must be between 0 and "
            f"{MAX_REPAIR_ATTEMPTS}.",
            file=sys.stderr,
        )
        return 2
    if not 0 < args.timeout <= 300:
        print("INVALID: --timeout must be greater than 0 and at most 300.", file=sys.stderr)
        return 2

    try:
        session = generate_candidates(
            args.description,
            count=args.count,
            repair_attempts=args.repair_attempts,
            config_path=args.config,
            timeout=args.timeout,
            model_override=args.model,
            prompt_id=args.prompt_id,
            temperature=args.temperature,
            top_p=args.top_p,
            seed=args.seed,
            seed_strategy=args.seed_strategy,
            seed_list=args.seed_list,
            candidate_variation_strategy=args.candidate_variation_strategy,
            generation_condition_id=args.generation_condition_id,
            experiment_pair_id=args.experiment_pair_id,
            score_policy=args.score_policy,
        )
        summary = build_candidate_summary(session)
        if args.summary_json is not None:
            write_json(args.summary_json, summary)
    except CandidateGenerationError as exc:
        if exc.session is not None:
            failed_summary = build_candidate_summary(exc.session)
            if args.summary_json is not None:
                write_json(args.summary_json, failed_summary)
            print(f"WROTE SESSION: {exc.session['session_path']}")
            if args.summary_json is not None:
                print(f"WROTE SUMMARY: {args.summary_json}")
            print(format_candidate_summary(failed_summary))
        print(f"Candidate generation failed: {exc}", file=sys.stderr)
        return 1
    except (
        OSError,
        json.JSONDecodeError,
        ConfigValidationError,
    ) as exc:
        print(f"Candidate generation failed: {exc}", file=sys.stderr)
        return 1

    print(f"WROTE SESSION: {session['session_path']}")
    if args.summary_json is not None:
        print(f"WROTE SUMMARY: {args.summary_json}")
    print(format_candidate_summary(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
