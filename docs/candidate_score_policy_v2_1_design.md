# Candidate Quality Score Policy v2.1 Adjustment Design

> Historical design note: production Policy 3 uses the reduced
> position/spacing/dimension-dispersion contract, not the provisional formulas
> below. See the
> [Policy 3 Production Score Report](policy_3_production_score_report.md).

## Status

Design and offline simulation only. This document does not change the
production score, Candidate Quality Metrics, Best Candidate selection, or
Ranking.

The recommended direction is Proposal B, but its semantic changes are large
enough that the production policy should be versioned as `3.0`, not `2.1`.
Implementation must wait for additional deterministic geometry metrics and a
separate review.

Production Opening Metrics validation was subsequently expanded to 17 sessions
and 51 candidates. Only one of seven comparable sessions showed a Metric
difference, limited to collision severity; distribution Metrics did not differ
within a comparable session. Policy 3.0 remains deferred. See
[Opening Metrics Validation Expansion Report](opening_metrics_validation_report.md).

## Constraints

Every proposal is:

- deterministic, local-only, explainable, and prompt-independent
- based only on saved ArchSeed JSON and deterministic geometry observations
- separate from Ranking and Best Candidate selection
- unable to guarantee regulatory compliance or architectural quality
- prohibited from inferring missing metrics, repair severity, building use, or
  prompt intent

`PARTIAL` scores are not re-normalized. `INVALID` and `NOT_CALCULATED`
candidates do not receive a normal comparison score. Saved v1 and v2 JSON is
not migrated or rewritten, and different major score versions are not directly
compared.

## Why Policy v2 Saturated

The first Policy v2 dataset contained 3 prompts, 3 sessions, and 9 candidates.
Every candidate was `VALID`, `COMPLETE`, unrepaired, and scored 100.

| Component | Why it was constant | Normal-candidate discrimination |
| --- | --- | --- |
| `structural_validity` | Every candidate was `VALID` | None in this dataset |
| `metrics_completeness` | Every metric set was `COMPLETE` | None |
| `repair_stability` | No candidate required repair | None |
| `opening_completeness` | Every candidate had a door and windows | None |
| `geometry_plausibility` | Aspect and opening ratios were inside broad full-point bands | None |

The first three components describe gates or processing history more than
normal geometry quality. Opening presence is useful as an observation but does
not prove quality. Only `geometry_plausibility` can distinguish normal
candidates with current metrics, and its step bands did not do so.

## Aspect Ratio Definition

The production metric is:

```text
max(width, depth) / min(width, depth)
```

For positive rectangular footprints it is always at least 1. The Policy v2
ranges below 1 are unreachable. Three options were considered:

1. Remove the below-1 ranges and score only the current `r >= 1` metric.
2. Replace the metric with a reciprocal or symmetric metric.
3. Keep the current metric and apply a continuous observation for `r >= 1`.

This design recommends option 3 for simulation. Option 1 should accompany any
future production policy. Option 2 changes the Metric contract and therefore
requires a separate Metric PR, explicit Metric versioning, and another policy
review. The production Metric is not changed here.

## Proposal A: Continuous Weighted Components

### Responsibility And Weights

| Component | Max | Input | Responsibility |
| --- | ---: | --- | --- |
| `structural_validity` | 30 | validation status | Preserve the v2 validity observation |
| `metrics_completeness` | 20 | metrics status | Preserve the v2 completeness observation |
| `repair_stability` | 15 | known repaired flag/status | Preserve the v2 repair observation |
| `opening_completeness` | 15 | door/window booleans | Preserve the v2 opening observation |
| `geometry_plausibility` | 20 | aspect ratio, opening ratio | Replace steps with continuous values |

The simulation uses:

```text
aspect_points =
  10 * clamp((5 - aspect_ratio) / 4, 0, 1)

opening_points =
  10 * clamp(1 - abs(opening_ratio - 0.20) / 0.20, 0, 1)
```

Door and window presence each contribute 7.5 points. A known repaired
candidate receives 5 of 15 repair points. `PARTIAL` completeness receives 5 of
20, and missing components receive zero without re-normalization.

Raw score is the component sum and final score is clamped to `[0, 100]`.

### Status, Warnings, And Compatibility

- `INVALID` or unavailable metrics: `NOT_CALCULATED`, score `null`
- incomplete metrics: `PARTIAL`, missing values receive zero
- missing repair data: warning and zero repair points
- proposed score version: `2.1`
- proposed breakdown schema: `3`
- saved v1/v2 data remains unchanged

### Advantages

- smallest conceptual change from v2
- continuous geometry values avoid broad full-point plateaus
- existing metrics are sufficient for implementation

### Failure Modes

- 65 of 100 points remain fixed for normal valid candidates
- opening presence remains a questionable quality proxy
- center `0.20` and slopes are provisional and can imply false precision
- repair and validity may later be counted again by Ranking
- identical metrics still produce identical scores

## Proposal B: Gate + Continuous Quality

### Gates And Components

`VALID` and metric availability become gates rather than score points.
`COMPLETE` and `PARTIAL` remain explicit score statuses. Repair and door/window
presence are recorded as metadata or warnings and are not score components.

The current-metric simulation contains:

| Component | Max | Input | Formula |
| --- | ---: | --- | --- |
| `aspect_non_extremeness` | 50 | aspect ratio | `50 * clamp((5 - r) / 4, 0, 1)` |
| `opening_ratio_non_extremeness` | 50 | opening ratio | `50 * clamp(1 - abs(x - 0.20) / 0.20, 0, 1)` |

Missing geometry inputs receive zero and are not re-normalized. Raw score is
the available component sum, clamped to `[0, 100]`.

### Status, Repair, And Warnings

- validation failure: gate failure, `NOT_CALCULATED`
- unavailable metrics: gate failure, `NOT_CALCULATED`
- partial metrics: `PARTIAL`; missing components remain zero
- repaired candidate: warning/metadata only
- missing opening types: warning/metadata only
- proposed score version: `3.0`
- proposed breakdown schema: `3`

Repair must be handled in one place only. If a future Ranking Policy prefers
unrepaired candidates, Score must not apply a second repair penalty.

### Advantages

- separates eligibility from absolute geometry observation
- removes the 65 fixed points that caused ceiling pressure
- avoids treating door/window existence as universal quality
- reduces double evaluation between Score and Ranking

### Failure Modes

- the two current geometry metrics are too weak for production ranking
- opening-ratio center and slopes are not validated across building types
- values can differ across prompts while remaining tied within each session
- high numerical precision can look more authoritative than the evidence

This proposal is recommended only as an architecture. The provisional two-term
formula is not recommended for production until additional metrics and broader
data are available.

## Proposal C: Penalty From Neutral Baseline

The simulation starts at 70 and applies only observable deductions:

| Component | Range | Rule |
| --- | ---: | --- |
| `neutral_baseline` | 70 | constant starting point |
| `aspect_penalty` | 0 to -20 | no penalty through 2; linear deduction to 5 |
| `opening_ratio_penalty` | 0 to -10 | no penalty from 0.02 through 0.60 |
| `repair_penalty` | 0 or -5 | only a known repair event |
| `partial_penalty` | 0 or -10 | explicit `PARTIAL` status |

Missing aspect or opening metrics receive the full related deduction. The raw
score is baseline plus deductions and is clamped to `[0, 100]`.

- proposed score version: `3.0`
- proposed breakdown schema: `3`

### Advantages

- easy to explain
- avoids automatically calling normal candidates perfect
- extreme and partial fixtures score below the neutral case

### Failure Modes

- normal candidates remain tied at 70
- thresholds still require evidence
- repair can be double-counted by future Ranking
- a neutral numeric baseline can still be mistaken for a quality guarantee

## Opening Completeness Decision

Door/window presence should move out of the absolute Score and become
observation metadata or a warning:

- presence does not establish quality
- more openings must not automatically mean a better result
- prompt agreement is outside prompt-independent scoring
- building type and use must not be inferred
- absence can be reported without declaring the candidate invalid

Future deterministic opening components should measure geometry consistency,
not mere count.

## Validity, Completeness, And Repair Decision

Recommended placement:

- validity: eligibility gate
- metrics completeness: score status and missing-component behavior
- repair: processing metadata, evaluated once by a future Ranking Policy if
  that policy explicitly chooses to use it

This prevents fixed normal-state points and reduces double evaluation.
`PARTIAL` never receives re-normalized points and cannot gain from missing
components. Unknown repair severity is never inferred.

## Additional Deterministic Metric Candidates

| Candidate metric | Current JSON sufficient? | Decision |
| --- | --- | --- |
| wall length distribution | Yes for rectangular exterior walls | Redundant with aspect ratio; low priority |
| perimeter-to-area ratio / compactness | Yes | Mostly another aspect transform; use cautiously |
| opening distribution balance by wall | Yes | Candidate for next Metric phase |
| duplicate opening geometry | Yes | Candidate for next Metric phase |
| overlapping opening rectangles | Yes | Candidate for next Metric phase |
| opening position within wall bounds | Yes | Candidate for next Metric phase |
| wall/opening level consistency | Yes | Candidate for next Metric phase |
| degenerate geometry | Partly covered by validation | Avoid duplicate scoring |
| disconnected geometry | Not represented by current rectangular model | Exclude |
| near-duplicate geometry | Requires a tolerance policy | Separate design required |

The recommended next Metric phase covers deterministic, prompt-independent
opening distribution, duplicate/overlap, position bounds, and wall/level
consistency observations. None is implemented here; data availability,
tolerances, fixture behavior, and the saved-data trial are documented in
[Additional Candidate Quality Metrics Design](candidate_quality_metrics_extension_design.md).

## Fixture Simulation

The design-only script evaluates 12 anonymous fixtures. Selected results:

| Fixture | Proposal A | Proposal B | Proposal C |
| --- | ---: | ---: | ---: |
| standard | 98.75 | 93.75 | 70 |
| aspect moderately extreme | 96.25 | 81.25 | 66.6667 |
| aspect very extreme | 90 | 50 | 50 |
| opening ratio low | 89 | 45 | 62.5 |
| opening ratio high | 88.75 | 43.75 | 66.25 |
| door only | 86.25 | 68.75 | 70 |
| window only | 86.25 | 68.75 | 70 |
| no openings | 73.75 | 43.75 | 60 |
| repaired | 88.75 | 93.75 | 65 |
| partial | 73.75 | 43.75 | 50 |
| invalid | null | null | null |
| metric missing | 75 | 50 | 40 |

All proposals are deterministic. Extreme and incomplete fixtures score below
the standard fixture. `PARTIAL` does not gain from missing data. These results
validate only the stated formulas, not architectural quality.

## Offline Simulation Of The Saved Policy v2 Dataset

The three saved sessions and nine candidates were read without modification.
The outputs are simulation-only and were not stored as production scores.

| Metric | Proposal A | Proposal B | Proposal C |
| --- | ---: | ---: | ---: |
| Minimum | 91.8452 | 59.2262 | 70 |
| Maximum | 94.4175 | 72.0876 | 70 |
| Mean | 93.3485 | 66.7428 | 70 |
| Median | 93.7829 | 68.9146 | 70 |
| Population standard deviation | 1.0941 | 5.4706 | 0 |
| Unique score count | 3 | 3 | 1 |
| 100-point rate | 0% | 0% | 0% |
| Top-score tie rate | 100% | 100% | 100% |
| All-candidates-equal session rate | 100% | 100% | 100% |

Proposal A component variance was nonzero only for
`geometry_plausibility` (`1.1971`). Proposal B variance was nonzero only for
`opening_ratio_non_extremeness` (`29.9277`). Proposal C component variance was
zero throughout.

The three scores in A and B distinguish prompts, not candidates within a
session. Candidates generated from each identical prompt had identical saved
metrics. A policy expression alone cannot distinguish candidates whose input
metrics are identical.

## Recommendation

Recommend the **Gate + Continuous Quality architecture**, after a separate
Metric expansion phase.

Do not adopt the provisional formulas or thresholds yet. Proposal A retains too
many fixed points and questionable opening-presence points. Proposal C removes
the 100-point ceiling but preserves normal-candidate ties and risks repair
double counting.

Because the recommendation changes component responsibilities, removes three
score components, and requires new metrics, it should be Score Policy `3.0`.
Breakdown schema `3` is required. No migration is required: legacy
`unversioned`, `2.0`, and future `3.0` records remain immutable and are analyzed
in separate major-version partitions.

The Analysis CLI already supports unknown component names and version
partitions. A future implementation would need only explicit reporting for new
gate outcomes and Metric versions; no Analyzer change is made here.

## Revalidation Plan

Before Ranking:

- use at least 3 to 5 prompts and at least 2 local models
- generate at least 3 candidates per prompt and at least 30 total candidates
- include repaired and unrepaired outcomes
- include `COMPLETE`, `PARTIAL`, and `NOT_CALCULATED`
- include deterministic geometry-difference fixtures
- report model and prompt partitions
- report score and component variance
- report selected/highest agreement, tie rate, and 100-point concentration
- repeat identical fixture runs to confirm reproducibility

## Ranking Gate

Ranking remains blocked until:

- unique score count is greater than one in representative session data
- not every session is tied
- at least one meaningful component has nonzero variance
- abnormal fixtures score below standard fixtures
- `PARTIAL` cannot unfairly exceed `COMPLETE`
- repair is evaluated exactly once
- identical inputs produce identical scores
- breakdown sums and version metadata are explicit
- differences exceed floating-point noise
- selected/highest disagreements can be explained

Numerical acceptance thresholds must be set only after the larger real-data
review. Score remains disconnected from Best Candidate selection.

The first Policy 3 foundation implementation and design-only trials did not
change this conclusion. Global geometry variation was observed, but no new
Metric varied inside the 17 comparable sessions. See the
[Policy 3 Metrics Foundation Report](policy_3_metrics_foundation_report.md).

The additional-Metric prototype found prompt-level variation but no
within-session variation in the saved nine-candidate dataset. Policy 3.0 must
therefore wait for production collision/distribution observations and another
multi-model distribution review.

The later
[Candidate Differentiation Metrics Report](candidate_differentiation_metrics_report.md)
records production observations and design-only Policy 3 trials. Those trials
do not change this document's Score v2/v2.1 boundary: weights, soft ranges,
repair responsibility, and production Score metadata remain unchanged.

## 0.8 boundary update

The 33-session paired validation supports conditional Policy 3 production
planning, but does not revise this v2.1 design. Score Policy v2, score metadata,
weights, Selection, and repair responsibility remain unchanged. Reduced Policy
3 candidates and trials are in the
[Policy 3 Readiness Report](policy_3_readiness_report.md).
