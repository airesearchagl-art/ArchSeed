from __future__ import annotations

import argparse
import copy
import glob
import json
import sys
from pathlib import Path
from typing import Any

try:
    from tools.candidate_fingerprint import calculate_candidate_fingerprints
    from tools.candidate_differentiation_metrics import (
        calculate_candidate_differentiation_metrics,
    )
    from tools.candidate_policy3_metrics import (
        calculate_policy3_foundation_metrics,
    )
except ModuleNotFoundError:
    from candidate_fingerprint import calculate_candidate_fingerprints
    from candidate_differentiation_metrics import (
        calculate_candidate_differentiation_metrics,
    )
    from candidate_policy3_metrics import calculate_policy3_foundation_metrics


def _candidate_path(value: Any, repository_root: Path) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    return path if path.is_absolute() else repository_root / path


def enrich_session(
    payload: dict[str, Any],
    *,
    repository_root: Path,
) -> tuple[dict[str, Any], int, int]:
    enriched = copy.deepcopy(payload)
    candidates = enriched.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("session JSON does not contain a candidates array")
    calculated = unavailable = 0
    for candidate in candidates:
        if not isinstance(candidate, dict):
            unavailable += 1
            continue
        path = _candidate_path(candidate.get("json_path"), repository_root)
        archseed_json = None
        if path is not None:
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(value, dict):
                    archseed_json = value
            except (OSError, json.JSONDecodeError):
                archseed_json = None
        status = candidate.get("final_validation_status")
        candidate["candidate_quality_metrics"] = (
            calculate_policy3_foundation_metrics(
                archseed_json,
                validation_status=status if isinstance(status, str) else "UNKNOWN",
            )
        )
        candidate["candidate_differentiation_metrics"] = (
            calculate_candidate_differentiation_metrics(
                archseed_json,
                validation_status=status if isinstance(status, str) else "UNKNOWN",
            )
        )
        candidate["candidate_fingerprints"] = calculate_candidate_fingerprints(
            archseed_json,
            validation_status=status if isinstance(status, str) else "UNKNOWN",
        )
        calculated += int(archseed_json is not None)
        unavailable += int(archseed_json is None)
    enriched["policy3_metrics_reanalysis"] = {
        "source_session_modified": False,
        "saved_scores_recalculated": False,
        "candidate_count": len(candidates),
        "candidate_json_loaded_count": calculated,
        "candidate_json_unavailable_count": unavailable,
        "candidate_fingerprints_recalculated": True,
    }
    return enriched, calculated, unavailable


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Add Policy 3 foundation Metrics to copies of saved candidate sessions."
        )
    )
    parser.add_argument("sessions", nargs="+", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repository_root = Path(__file__).resolve().parents[1]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    sources = []
    for value in args.sessions:
        matches = [Path(path) for path in glob.glob(str(value), recursive=True)]
        sources.extend(matches or [value])
    for source in sorted(sources, key=lambda path: path.as_posix()):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("root value is not an object")
            enriched, calculated, unavailable = enrich_session(
                payload,
                repository_root=repository_root,
            )
            output = args.output_dir / source.name
            output.write_text(
                json.dumps(enriched, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(
                f"WROTE: {output} "
                f"(loaded={calculated}, unavailable={unavailable})"
            )
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures += 1
            print(f"FAILED: {source}: {exc}", file=sys.stderr)
    return 2 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
