from __future__ import annotations

import copy

from tools.candidate_fingerprint import calculate_candidate_fingerprints


def candidate() -> dict:
    return {
        "schemaVersion": "archseed.v0.1",
        "units": "mm",
        "project": {"name": "Fingerprint fixture"},
        "building": {
            "footprint": {"width": 8000, "depth": 6000},
            "levels": [{"name": "Level 1", "height": 3000}],
            "openings": [
                {
                    "type": "door",
                    "level": 0,
                    "wall": "south",
                    "offset_mm": 1000,
                    "width_mm": 900,
                    "height_mm": 2100,
                },
                {
                    "type": "window",
                    "level": "Level 1",
                    "wall": "north",
                    "offset_mm": 2000,
                    "width_mm": 1200,
                    "height_mm": 1200,
                    "sill_height_mm": 900,
                },
            ],
            "wallThickness": 150,
            "slabThickness": 180,
            "roof": {"type": "flat", "parapetHeight": 300},
        },
    }


def test_fingerprints_are_deterministic_and_versioned() -> None:
    first = calculate_candidate_fingerprints(candidate(), validation_status="VALID")
    second = calculate_candidate_fingerprints(candidate(), validation_status="VALID")
    assert first == second
    assert first["candidate_fingerprint_schema_version"] == "1.0"
    assert first["hash_algorithm"] == "sha256"
    assert len(first["raw_fingerprint"]) == 64


def test_structural_fingerprint_ignores_opening_order_only() -> None:
    original = candidate()
    reordered = copy.deepcopy(original)
    reordered["building"]["openings"].reverse()
    left = calculate_candidate_fingerprints(original, validation_status="VALID")
    right = calculate_candidate_fingerprints(reordered, validation_status="VALID")
    assert left["raw_fingerprint"] != right["raw_fingerprint"]
    assert left["structural_fingerprint"] == right["structural_fingerprint"]


def test_coarse_fingerprint_distinguishes_topology_not_exact_dimensions() -> None:
    original = candidate()
    changed_dimension = copy.deepcopy(original)
    changed_dimension["building"]["openings"][0]["offset_mm"] = 1300
    changed_topology = copy.deepcopy(original)
    changed_topology["building"]["openings"][0]["wall"] = "east"
    base = calculate_candidate_fingerprints(original, validation_status="VALID")
    dimension = calculate_candidate_fingerprints(
        changed_dimension, validation_status="VALID"
    )
    topology = calculate_candidate_fingerprints(changed_topology, validation_status="VALID")
    assert base["structural_fingerprint"] != dimension["structural_fingerprint"]
    assert base["coarse_fingerprint"] == dimension["coarse_fingerprint"]
    assert base["coarse_fingerprint"] != topology["coarse_fingerprint"]


def test_invalid_candidate_is_not_force_fingerprinted() -> None:
    result = calculate_candidate_fingerprints(candidate(), validation_status="INVALID")
    assert result["calculation_status"] == "NOT_CALCULATED"
    assert result["raw_fingerprint"] is None
    assert result["warnings"]
