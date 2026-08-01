# Opening Metrics Validation Expansion Report

Opening Metrics schema `1.0` remains unchanged by the separate Candidate
Quality Metrics foundation. Cross-Metric observations and Policy 3 design-only
trials are documented in the
[Policy 3 Metrics Foundation Report](policy_3_metrics_foundation_report.md).

## Scope

This report expands production Opening Metrics validation and matures the
read-only Analysis CLI. It does not change the production Metric formula,
schema `1.0`, tolerance `0.000001 mm`, Quality Score Policy v2, Best Candidate
selection, Ranking, Validator, Repair Loop, JSON Schema, SketchUp importer, or
LM Studio connection behavior.

- Base commit: `43329a29c6bd16fc2417074210c33c78a85ae223`
- Analysis report version: `0.4`
- Environment: Windows, Python 3.12, localhost LM Studio only
- Candidate settings: 3 candidates, 1 repair attempt, temperature 0
- Storage: generated candidates, sessions, summaries, and analysis JSON remain
  ignored by Git

## Dataset

The cumulative dataset contains 17 sessions, 51 candidates, 3 local models,
and 8 anonymous prompts. The previous 11-session/33-candidate dataset is
included unchanged.

| Model | Candidates |
| --- | ---: |
| `ministral-3-14b-instruct-2512` | 24 |
| `qwen/qwen3.5-9b` | 24 |
| `gemma-4-12b-coder-fable5-composer2.5-v1` | 3 |

The three added prompt classes cover a community room, an evenly windowed
reading room, and a same-wall gallery. Model outcomes are observations of these
local runs, not general model evaluations. Seed metadata was unavailable and
is not inferred.

## Status Results

| Observation | Count |
| --- | ---: |
| Raw validation `VALID` | 21 |
| Raw validation `INVALID` | 30 |
| Opening Metrics `COMPLETE` | 21 |
| Opening Metrics `PARTIAL` | 0 |
| Opening Metrics `NOT_CALCULATED` | 30 |
| Opening Metric schema `1.0` | 51 |
| Malformed Opening Metric records | 0 |

Raw repair status is retained separately from the compatibility-normalized
repair distribution:

| Raw repair status | Count |
| --- | ---: |
| `NOT_NEEDED` | 21 |
| `SUCCEEDED` | 0 |
| `FAILED` | 6 |
| `NOT_APPLICABLE` | 24 |
| `UNKNOWN`, absent, null, unsupported | 0 |

The normalized compatibility distribution is `NOT_NEEDED: 21` and
`UNKNOWN: 30`. Keeping both views prevents `FAILED` and `NOT_APPLICABLE` from
being lost while preserving existing report consumers.

## Collision Results

Natural generation produced:

- exact duplicate pairs: 0
- non-duplicate overlap pairs: 6
- candidates with any collision: 3
- total overlap area: `3,120,000 mm^2`
- collision rate over all Opening Metric records: `3 / 51` = 5.88%
- collision-calculable candidates: 21
- collision rate among calculable candidates: `3 / 21` = 14.29%

The all-record rate includes `NOT_CALCULATED` Opening Metric payloads. The
calculable rate includes only candidates with finite duplicate or overlap pair
counts. Both are observation rates, not quality scores.

Collision severity among the 21 calculable candidates:

| Metric | Min | Max | Mean | Median | Population std. dev. | P25 | P75 | P90 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Overlap pair count | 0 | 2 | 0.2857 | 0 | 0.6999 | 0 | 0 | 2 |
| Total overlap area (`mm^2`) | 0 | 2,160,000 | 148,571.43 | 0 | 471,212.07 | 0 | 0 | 480,000 |
| Maximum overlap ratio | 0 | 0.5714 | 0.0399 | 0 | 0.1251 | 0 | 0 | 0.1333 |

Percentiles use deterministic linear interpolation at `(n - 1) * q` over
finite sorted values. Null, absent, boolean, NaN, infinity, and malformed
values are not included.

## Distribution Results

Statistics below use the 21 calculable candidates.

| Metric | Min | Max | Mean | Population variance | Unique |
| --- | ---: | ---: | ---: | ---: | ---: |
| Maximum wall concentration | 0.30 | 1.00 | 0.5238 | 0.0491 | 5 |
| Normalized Shannon entropy | 0.00 | 0.9855 | 0.6896 | 0.1247 | 5 |
| Gini coefficient | 0.10 | 0.75 | 0.3405 | 0.0598 | 5 |
| Duplicate pair count | 0 | 0 | 0 | 0 | 1 |
| Overlap pair count | 0 | 2 | 0.2857 | 0.4898 | 2 |
| Total overlap area (`mm^2`) | 0 | 2,160,000 | 148,571.43 | 222,040,816,326.53 | 3 |
| Maximum overlap ratio | 0 | 0.5714 | 0.0399 | 0.0156 | 3 |

These values describe geometry observations. A larger concentration, entropy,
Gini, pair count, area, or ratio is not automatically better or worse.

## Session Differences

Seven sessions had calculable Opening Metrics. One session had a collision
severity difference; no session had a distribution difference.

| Observation | Result |
| --- | ---: |
| Comparable sessions | 7 |
| Sessions with any Metric difference | 1 |
| Sessions with collision difference | 1 |
| Sessions with distribution difference | 0 |
| All-equal sessions | 6 |
| Difference session rate | 14.29% |

This confirms one non-zero discrimination path, but not broad within-session
discrimination. Model and prompt effects remain confounded.

## Representative Fixtures

The anonymous fixed fixture contains 18 cases:

- no collision
- one duplicate pair and three duplicate openings
- below, at, and above the `0.000001 mm` tolerance
- partial overlap and full containment
- touching, horizontal-only, and vertical-only non-overlap
- different wall, level, and type
- multiple independent overlaps
- mixed duplicate and overlap
- malformed opening and unsupported wall

Each case fixes expected status, pair counts, total overlap area, maximum
overlap ratio, warning codes, and missing-field count. Production Metrics and
Analysis consume the same fixture. Repeated calculation and JSON round trips
produce the same semantic result. Natural and fixture observations are
reported separately; fixture collisions are not counted as generated evidence.

`PARTIAL` and `NOT_CALCULATED` paths additionally cover missing wall, offset,
width, height, invalid candidate status, non-array openings, malformed records,
boolean values, NaN, and infinity. Analysis can preserve independent saved
distribution/collision statuses without changing production calculation.

## Analysis 0.4

Analysis `0.4` preserves prior fields and adds:

- raw repair and raw validation status distributions
- explicit repair outcome counts and compatibility-normalized repair status
- status analysis by model, prompt, and session
- distribution and collision status distributions
- calculation-status rates and schema-version grouping
- zero/non-zero counts and P25/P75/P90
- collision-calculable rate and duplicate/overlap rates
- collision severity statistics
- comparable/all-equal/difference session counts
- collision-vs-distribution session differences
- deterministic reproducibility metadata

`calculation_status_distribution` includes `COMPLETE`, `PARTIAL`,
`NOT_CALCULATED`, and `UNAVAILABLE` across all candidate records.
`calculation_status_rates` divides each of those counts by all candidate
records. `calculation_status_rates_among_available` excludes `UNAVAILABLE` and
uses `candidates_with_opening_quality_metrics` as its denominator. The
available-rate field is `null` when no Opening Metrics payload is available;
both rate groups are `null` for an empty input. An absent Opening Metrics
payload is `UNAVAILABLE`, not a malformed record.

Legacy session-only, summary-only, mixed, missing-schema, absent-field, and
malformed inputs remain readable. Mixed schema versions produce a warning and
are not silently inferred.

## Comparison With The Previous Dataset

| Observation | Previous | Expanded |
| --- | ---: | ---: |
| Sessions | 11 | 17 |
| Candidates | 33 | 51 |
| Prompts | 5 | 8 |
| Models | 3 | 3 |
| `COMPLETE` | 12 | 21 |
| `NOT_CALCULATED` | 21 | 30 |
| Calculable collision records | 12 | 21 |
| Collision candidates | 3 | 3 |
| Collision rate among calculable | 25% | 14.29% |
| Comparable sessions | 4 | 7 |
| Sessions with any difference | 1 | 1 |

The added data increases coverage but does not increase the number of
collision-differentiated sessions.

## Policy 3.0 Decision

**Decision: additional data required before reconsideration.**

Opening Metrics remain observation and warning data. Exact duplicate and
overlap detection are deterministic and suitable for diagnostics or a future
additional validation discussion. Distribution Metrics have no established
context-free quality direction. Collision severity has varied in only one of
seven comparable sessions, and no naturally generated exact duplicate or
successful repair candidate was observed.

Policy 3.0, Score connection, and Ranking therefore remain unimplemented.
Before reconsideration, collect more valid sessions with non-zero collision
variation, successful repair outcomes, representative serialization data, and
false-positive review. Avoid applying both a validation gate and a score
penalty to the same collision without an explicit responsibility decision.

| Observation | Current responsibility | Future consideration |
| --- | --- | --- |
| Distribution Metrics | Observation only | Retain until a context-free quality direction exists |
| Exact duplicate | Warning | Consider additional validation only after false-positive review |
| Non-duplicate overlap | Warning | Consider severity-aware validation; do not assume every overlap is invalid |
| Collision severity | Observation only | Policy 3.0 input remains deferred |

No collision field is currently a Score component. Moving a field to
validation or Score requires a separate proposal so the same defect is not
evaluated twice.

## Boundaries And Next Work

Best Candidate selection remains:

1. `VALID`
2. no repair
3. generation order

Quality Score remains unused by selection. No regulatory compliance or
architectural quality guarantee is made.

Next analysis candidates:

- raw repair transitions before and after each attempt
- more natural exact-duplicate and collision cases
- normalized severity candidates by opening count, wall span, or geometry size
- representative tolerance checks across serializers
- explicit warning-vs-validation-vs-score responsibility
- Policy 3.0 design review only after broader within-session variation

The later
[Candidate Differentiation Metrics Report](candidate_differentiation_metrics_report.md)
normalizes these collision observations for diagnostics while preserving
Opening Metrics schema `1.0`, tolerance `0.000001 mm`, and the current
warning-only responsibility.
