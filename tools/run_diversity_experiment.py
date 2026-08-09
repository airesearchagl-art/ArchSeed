from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

try:
    from tools.generate_candidates_with_lmstudio import (
        CandidateGenerationError,
        build_candidate_summary,
        generate_candidates,
    )
    from tools.generate_with_lmstudio import write_json
except ModuleNotFoundError:
    from generate_candidates_with_lmstudio import (
        CandidateGenerationError,
        build_candidate_summary,
        generate_candidates,
    )
    from generate_with_lmstudio import write_json


def _load_manifest(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    sessions = payload.get("sessions") if isinstance(payload, dict) else None
    if not isinstance(sessions, list) or not sessions:
        raise ValueError("manifest must contain a non-empty sessions array")
    required = {"run_id", "description", "model", "prompt_id", "condition_id", "pair_id"}
    for index, session in enumerate(sessions, start=1):
        if not isinstance(session, dict) or not required <= session.keys():
            raise ValueError(f"manifest session {index} is missing required fields")
    return sessions


def run_manifest(
    sessions: list[dict[str, Any]],
    *,
    config_path: Path,
    output_root: Path,
    session_root: Path,
    summary_root: Path,
    timeout: float,
) -> dict[str, Any]:
    results = []
    for index, specification in enumerate(sessions, start=1):
        run_id = str(specification["run_id"])
        summary_path = summary_root / f"{run_id}.summary.json"
        if summary_path.is_file():
            results.append({"run_id": run_id, "status": "SKIPPED_EXISTING"})
            print(f"[{index}/{len(sessions)}] SKIPPED_EXISTING {run_id}", flush=True)
            continue
        print(f"[{index}/{len(sessions)}] RUNNING {run_id}", flush=True)
        try:
            session = generate_candidates(
                str(specification["description"]),
                count=int(specification.get("count", 3)),
                repair_attempts=int(specification.get("repair_attempts", 1)),
                config_path=config_path,
                output_root=output_root,
                session_root=session_root,
                timeout=timeout,
                model_override=str(specification["model"]),
                prompt_id=str(specification["prompt_id"]),
                run_id=run_id,
                temperature=specification.get("temperature"),
                top_p=specification.get("top_p"),
                seed=specification.get("seed"),
                seed_strategy=str(specification.get("seed_strategy", "server-default")),
                candidate_variation_strategy=str(
                    specification.get("candidate_variation_strategy", "identical")
                ),
                generation_condition_id=str(specification["condition_id"]),
                experiment_pair_id=str(specification["pair_id"]),
            )
            status = "COMPLETED"
        except CandidateGenerationError as exc:
            if exc.session is None:
                results.append({"run_id": run_id, "status": "FAILED", "error": str(exc)})
                print(f"[{index}/{len(sessions)}] FAILED {run_id}: {exc}", flush=True)
                continue
            session = exc.session
            status = "COMPLETED_NO_VALID_CANDIDATE"
        summary_root.mkdir(parents=True, exist_ok=True)
        write_json(summary_path, build_candidate_summary(session))
        results.append(
            {
                "run_id": run_id,
                "status": status,
                "session_path": session.get("session_path"),
                "summary_path": summary_path.as_posix(),
            }
        )
        print(f"[{index}/{len(sessions)}] {status} {run_id}", flush=True)
    return {
        "requested_session_count": len(sessions),
        "status_distribution": dict(
            sorted(
                {
                    status: sum(result["status"] == status for result in results)
                    for status in {result["status"] for result in results}
                }.items()
            )
        ),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run resumable local-only diversity experiments.")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("generated/candidates"))
    parser.add_argument("--session-root", type=Path, default=Path("draft_sessions/v08_sessions"))
    parser.add_argument("--summary-root", type=Path, default=Path("draft_sessions/v08_summaries"))
    parser.add_argument("--report", type=Path, default=Path("draft_sessions/v08_experiment_run.json"))
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)
    if not 0 < args.timeout <= 300:
        parser.error("--timeout must be greater than 0 and at most 300")
    report = run_manifest(
        _load_manifest(args.manifest),
        config_path=args.config,
        output_root=args.output_root,
        session_root=args.session_root,
        summary_root=args.summary_root,
        timeout=args.timeout,
    )
    write_json(args.report, report)
    print(json.dumps(report["status_distribution"], sort_keys=True), flush=True)
    return 0 if "FAILED" not in report["status_distribution"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
