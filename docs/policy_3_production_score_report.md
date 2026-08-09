# Policy 3 Shadow Quality Score Contract

> Human-review preparation does not change this contract or formula. Policy v2 remains
> production/default and v3 remains explicit `SHADOW`. See the
> [Human Review Report](policy_3_human_review_report.md); its current human review count
> is zero, so production re-promotion remains unavailable.

## Decision and scope

- base commit: `8133945d03d345482b544613215804c3be238f4f`
- Quality Score / scoring policy version: `3.0`
- policy ID: `archseed-policy3-spatial-quality`
- breakdown schema: `3`; Analysis: `0.9`
- policy status: `SHADOW`
- production default: Policy v2
- Selection connection: no; Ranking: not implemented

Policy 3 is a deterministic, prompt-independent shadow observation over saved
geometry Metrics. It does not prove architectural quality, prompt conformance,
code compliance, or constructability. New multiple-candidate generation keeps
production Policy v2 by default. Policy 3 runs only with explicit
`--score-policy v3`. Existing JSON is neither migrated nor assigned an inferred
version. Baseline generation remains the production default and moderate
sampling remains optional.

Production promotion is deferred because the formulas encode lower variance as
higher score. That is an unvalidated uniformity preference, and pathological
duplicate/overlap candidates can receive near-maximum or maximum totals.

## Contract and gate

Every result contains `quality_score_version`, `scoring_policy_id`,
`scoring_policy_version`, `breakdown_schema_version`, `score_status`,
`score_total`, `score_max`, `score_components`, `score_gate`, `score_warnings`,
and `source_metric_schema_versions`. Compatibility aliases under
`quality_score*` retain existing readers; the authoritative v3 gate outcome is
`score_status`.

Every v3 result also declares `score_policy_status: SHADOW`,
`selection_eligible: false`, `ranking_eligible: false`, and
`quality_correctness_validated: false`.

Source versions are read, never inferred: Opening Metrics `1.0`, Candidate
Quality Metrics `2.0`, and Candidate Differentiation Metrics `1.0`. A missing
source is `NOT_SCORED_METRICS_UNAVAILABLE`; an explicit mismatch is
`NOT_SCORED_UNSUPPORTED`.

The gate is separate from points:

1. final validation is `VALID`
2. required Metric documents have supported versions and status `COMPLETE` or
   `PARTIAL`
3. opening geometry, wall assignment, and level reference completeness ratios
   are finite and `1.0`
4. position, spacing, and dimensions are `COMPLETE`, with finite source values

`PARTIAL` is scoreable only when optional components alone are absent.
`NOT_CALCULATED` and required partial/missing components are not scoreable.
Missing components receive neither zero nor a reduced denominator; weights are
never redistributed. Statuses are `SCORED`, `NOT_SCORED_INVALID`,
`NOT_SCORED_METRICS_UNAVAILABLE`, `NOT_SCORED_INCOMPLETE`, and
`NOT_SCORED_UNSUPPORTED`.

## Components and normalization

The shadow trial is limited to three non-identical observations. Position
and spacing describe different spatial relations; dimension dispersion
describes size consistency and is not derived from location.

| Component | Weight | Raw source | Normalization |
| --- | ---: | --- | --- |
| position | 40 | normalized center-position variance | `clamp(exp(-10 * raw), 0, 1)` |
| spacing | 35 | normalized gap variance | `clamp(exp(-10 * raw), 0, 1)` |
| dimension dispersion | 25 | mean width/height/area CV | `clamp(exp(-raw_mean), 0, 1)` |

Each weighted value is `normalized_value * weight`; total is the fixed sum
rounded to six decimals. Raw values are not rounded. Finite checks and clamp
bound total to 0–100. Raw zero is normalized one; the normalized value tends
toward zero as a non-negative raw value grows. Negative variance/CV input is
outside the raw domain and is not scored. These readiness transforms do
not assert that uniform placement is universally good or that more diversity
means more quality.

Raw zero is the maximum for every component. The formulas therefore prefer
minimum position dispersion, minimum spacing dispersion, and identical
dimensions. This meaning is why the contract remains shadow-only; no arbitrary
target, bell curve, collision penalty, or replacement formula is introduced.

Completeness and validation are gates, not points. Repair is `OUTSIDE_SCORE`.
Collision/duplicate diagnostics are warning-only and never change total.
Wall coverage, opening distribution, vertical placement, footprint perimeter,
perimeter/area, compactness, and aspect deviation remain observations.
Warnings and missing reasons have deterministic order.

## Session, Summary, stdout, and Analysis

Candidate Session saves the full result independently for every candidate.
Summary saves each result plus selected score, highest score candidate(s), tie
count, and selected/highest agreement, explicitly marked
`quality_score_used_for_selection: no`. Stdout also distinguishes deterministic
selection from highest Policy score.

Analysis `0.9` preserves prior fields and adds `policy3_score_analysis`:

- policy/status/reason and score/component distributions with p25/p75/p90
- model, prompt, generation-condition, validation, and repair partitions
- session total/component variance, ties, all-equal and difference rates
- selected/highest observation and an explicit v2/v3 comparison boundary

Mixed v2/v3 records remain major-version partitions. Missing versions remain
`unversioned`. `tools/reevaluate_policy3_scores.py` recalculates v3 in memory
without rewriting source JSON. Its pairwise order comparison is diagnostic,
not a production Ranking. Lower concentration, more unique scores, and fewer
ties are diagnostic only and do not establish quality correctness.

## Representative fixtures

Focused and existing suites cover: standard valid; position-, spacing-,
dimension-, and all-component changes; identical Metrics; invalid; unavailable;
optional/required partial; `NOT_CALCULATED`; collision; duplicate; repair
success/failure; 0/1/multiple openings; unsupported wall; unresolved level;
NaN/infinity; negative geometry; old v2; mixed v2/v3; missing/malformed
version/score; ties; selected different from/equal to highest. Assertions cover
status, gate, components, total, warnings, version, and unchanged selection.

### Pathological shadow fixtures

All fixtures remain Validator `VALID`, pass the v3 gate, and demonstrate the
variance-minimization risk:

| Fixture | v3 total | position / spacing / dimensions raw | Collision observation |
| --- | ---: | --- | --- |
| two identical duplicate openings | 100.000000 | 0 / 0 / 0 | duplicate pair 1; warning |
| identical-size openings, offsets 1000/1200 mm | 99.960020 | 0.0001 / 0 / 0 | overlap pair 1; warning |
| same-position window and door | 100.000000 | 0 / 0 / 0 | overlap pair 1; warning |
| three perfectly uniform gaps | 90.637134 | position nonzero / 0 / 0 | no collision |
| identical dimensions at varied positions | component 25/25 | dimensions raw 0 | no collision |

Collision warnings do not alter the total. A high shadow score alongside a
duplicate/overlap warning is evidence of unvalidated semantics, not evidence
that the candidate is high quality.

## Offline real-data reevaluation

The ignored readiness dataset contained 47 sessions and 141 candidates. No
external API, project data, or saved-JSON rewrite was used.

| Result | Policy 3 v3 |
| --- | ---: |
| candidates / scored | 141 / 49 |
| invalid / Metrics unavailable | 70 / 22 |
| comparable sessions | 16 |
| min / max | 67.184657 / 85.426018 |
| mean / median / population stddev | 80.866776 / 81.751614 / 4.107597 |
| p25 / p75 / p90 | 80.168629 / 84.326881 / 85.219393 |
| unique / 100 points | 30 / 0 (0%) |
| top-score tie | 8/16 (50.00%) |
| all equal / difference | 6/16 (37.50%) / 10/16 (62.50%) |
| selected/highest agreement | 12/16 (75.00%) |

Weighted component population standard deviations were position `4.247725`,
spacing `1.681620`, and dimensions `1.856187`. Mean within-session component
variances were `6.351969`, `0.496293`, and `0.885605`; total-score mean
within-session variance was `6.347728`. Position contributes most observed
separation; spacing remains comparatively concentrated.

### Same-candidate v2/v3 comparison

| Observation (49 candidates / 16 sessions) | v2 | v3 |
| --- | ---: | ---: |
| 100-point concentration | 39/49 (79.59%) | 0/49 (0%) |
| unique scores | 4 | 30 |
| top-score tie | 14/16 (87.50%) | 8/16 (50.00%) |
| all-equal sessions | 13/16 (81.25%) | 6/16 (37.50%) |

Pairwise order changed in 62.50% of comparable sessions. This is diagnostic,
not a rank. Reduced concentration and ties satisfy acceptance preconditions but
do not validate architectural correctness.

### Partitions and limits

- Gemma coder: 15 scored, mean `81.863696`
- Ministral: 34 scored, mean `80.426958`
- Gemma QAT and Qwen: zero scored because saved candidates were unavailable or
  invalid; this is model-specific
- generation conditions: baseline 8, moderate 8, moderate+increment 5,
  candidate-index 6, moderate+candidate-index 4, increment-seed 3,
  variation-axis 1, unreported 14 scored
- prompt partitions range from 0 to 15 scored and must not be generalized

Only 49/141 candidates and 16/47 sessions support numeric comparison. The data
does not sufficiently cover collisions, partial geometry, building types, or
independent quality labels.

## Promotion decision and timing

Production promotion is **not accepted**. The contract is deterministic and
versioned, but its direction encodes an unvalidated uniformity preference and
is manipulable by repeated/overlapping geometry. Policy v2 remains production.

**Selection readiness:** not ready. Selected/highest disagreement is expected
because Score is unused and is not a selector defect.

**Ranking:** defer until after a Selection proposal and its validation. No
score ordering, threshold, or tie-breaker is introduced here.

Re-promotion requires a quality meaning that does not equate uniformity or
diversity with quality, independently justified normalization/targets, explicit
pathological and manipulation acceptance criteria, broader valid data with
independent review labels, stable gate behavior, and a separate review before
any Selection or Ranking connection.

## 0.10 independent ground-truth result

The subsequent independent validation fixed 16 synthetic acceptance fixtures
and analyzed 122 deduplicated saved VALID candidates. Fixture pairwise agreement
was 2/23 (8.70%); two manipulation cases worsened from `ACCEPT` to `REJECT`
while v3 increased. ACCEPT and REJECT score ranges overlapped in both fixture
and broader datasets. The current formula therefore requires redesign and is
not ready for production re-promotion. Policy v2 remains production/default;
v3 remains explicit `SHADOW` with no Selection or Ranking connection. See the
[Policy 3 Quality Ground Truth Report](policy_3_quality_ground_truth_report.md).
