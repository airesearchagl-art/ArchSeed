from __future__ import annotations

import hashlib
import json
import math
from typing import Any


FINGERPRINT_SCHEMA_VERSION = "1.0"
CANONICALIZATION_VERSION = "1.0"
HASH_ALGORITHM = "sha256"


def _finite_json(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite numbers cannot be fingerprinted")
        return value
    if isinstance(value, list):
        return [_finite_json(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _finite_json(child)
            for key, child in sorted(value.items(), key=lambda item: str(item[0]))
        }
    raise ValueError(f"unsupported JSON value: {type(value).__name__}")


def _digest(value: Any) -> str:
    encoded = json.dumps(
        _finite_json(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _structural_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    building = candidate.get("building")
    building = building if isinstance(building, dict) else {}
    openings = building.get("openings")
    openings = openings if isinstance(openings, list) else []
    normalized_openings = sorted(
        (_finite_json(item) for item in openings if isinstance(item, dict)),
        key=lambda item: json.dumps(
            item,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
    )
    return {
        "schemaVersion": candidate.get("schemaVersion"),
        "units": candidate.get("units"),
        "building": {
            "footprint": building.get("footprint"),
            "levels": building.get("levels"),
            "openings": normalized_openings,
            "wallThickness": building.get("wallThickness"),
            "slabThickness": building.get("slabThickness"),
            "roof": building.get("roof"),
        },
    }


def _coarse_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    building = candidate.get("building")
    building = building if isinstance(building, dict) else {}
    footprint = building.get("footprint")
    footprint = footprint if isinstance(footprint, dict) else {}
    width = footprint.get("width")
    depth = footprint.get("depth")
    shape = "unknown"
    if (
        isinstance(width, (int, float))
        and not isinstance(width, bool)
        and isinstance(depth, (int, float))
        and not isinstance(depth, bool)
        and width > 0
        and depth > 0
    ):
        ratio = max(float(width), float(depth)) / min(float(width), float(depth))
        shape = "near_square" if ratio <= 1.1 else "rectangular" if ratio <= 2 else "elongated"

    openings = building.get("openings")
    openings = openings if isinstance(openings, list) else []
    topology: dict[str, int] = {}
    for opening in openings:
        if not isinstance(opening, dict):
            continue
        key = "|".join(
            str(opening.get(name, "unknown"))
            for name in ("level", "wall", "type")
        )
        topology[key] = topology.get(key, 0) + 1
    levels = building.get("levels")
    return {
        "footprint_shape": shape,
        "level_count": len(levels) if isinstance(levels, list) else None,
        "opening_topology": dict(sorted(topology.items())),
    }


def calculate_candidate_fingerprints(
    candidate: dict[str, Any] | None,
    *,
    validation_status: str,
) -> dict[str, Any]:
    warnings: list[str] = []
    result: dict[str, Any] = {
        "candidate_fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
        "canonicalization_version": CANONICALIZATION_VERSION,
        "hash_algorithm": HASH_ALGORITHM,
        "calculation_status": "NOT_CALCULATED",
        "raw_fingerprint": None,
        "structural_fingerprint": None,
        "coarse_fingerprint": None,
        "warnings": warnings,
    }
    if validation_status != "VALID" or not isinstance(candidate, dict):
        warnings.append("Fingerprints require a VALID ArchSeed JSON object.")
        return result
    try:
        result.update(
            {
                "calculation_status": "COMPLETE",
                "raw_fingerprint": _digest(candidate),
                "structural_fingerprint": _digest(_structural_candidate(candidate)),
                "coarse_fingerprint": _digest(_coarse_candidate(candidate)),
            }
        )
    except (TypeError, ValueError) as exc:
        warnings.append(f"Fingerprint calculation failed: {exc}")
    return result
