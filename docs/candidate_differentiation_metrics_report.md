# Candidate Differentiation Metrics Report

## Status And Boundaries

- Base commit: `15787efbb14094e2a686de95c3c363e9755bbbfb`
- Candidate Differentiation Metrics schema: `1.0`
- Analysis report version: `0.6`
- Geometry comparison tolerance: `0.000001 mm`
- Production Score Policy: unchanged v2
- Best Candidate selection: `VALID`, no repair, generation order
- Ranking: not implemented

The Metric family is deterministic, local-only, prompt-independent, and
calculated directly from ArchSeed JSON. It does not infer building use,
regulatory compliance, or architectural quality. Metric values, warnings,
Score, selection, and Ranking remain separate responsibilities.

## Metric Definitions

### Wall Position

For each supported opening wall, the wall span is normalized to `0.0..1.0`.
Normalized start, end, and center positions use `offset_mm`, `width_mm`, and the
wall span. Edge clearances retain raw out-of-bounds values instead of clamping.
Candidate aggregates include center statistics, center-position population
variance, minimum/mean edge clearance, edge-near count, and overflow count.
The edge-near threshold is diagnostic and is not a Score threshold.

### Same-Wall Spacing

Openings are grouped by resolved level and wall, then ordered by offset and
source index. An adjacent gap is `next.start - current.end`: positive means a
gap, zero means contact, and negative means overlap. Millimeter and wall-span
normalized aggregates are recorded. Groups with fewer than two openings have
zero gap count and `null` gap statistics.

### Dimensions

Width, height, and nominal area distributions include minimum, maximum, mean,
median, population variance, coefficient of variation, and unique-value count.
The coefficient of variation is population standard deviation divided by a
positive mean. It is dimensionless and has no inherent good/bad direction.

### Vertical Placement

The clear wall height is the resolved level height minus slab thickness, using
the same default slab thickness as the Validator. Sill, top, and center ratios
are normalized by clear wall height. Below-base and top-overflow counts are
observations only and do not add a Validator rule.

### Wall Coverage

Nominal opening widths are divided by the total available span for each wall
across all levels. Aggregates include minimum, maximum, mean, population
variance, range, Gini coefficient, covered-wall count and ratio, and maximum
coverage. This describes distribution; balanced or concentrated coverage is
not declared better.

### Collision Normalization

The existing Opening Metrics duplicate/overlap observations are normalized by
nominal opening area, possible unordered pair count, and opening count. The
diagnostic severity index is an explicitly labeled average of bounded normalized
observations. It is not connected to Score or validation and does not change
Opening Metrics schema `1.0` or its tolerance.

## Status, Missing Data, And Warnings

The overall and each component use `COMPLETE`, `PARTIAL`, or
`NOT_CALCULATED`. Component-specific `missing_fields` preserve source paths.
Boolean values, non-finite numbers, non-positive dimensions, unsupported walls,
and unresolved levels are not converted into guessed geometry. Warnings have
stable codes/messages and deterministic order. The output is JSON serializable;
raw calculation values are not rounded for display.

Zero openings and one opening are valid boundary cases. Their count fields are
zero or one, while statistics requiring observations or pairs remain `null`.
A zero or unavailable wall span prevents the affected normalized calculation
and cannot cause division by zero.

## Session, Summary, And Analysis

Every generated candidate stores the full `candidate_differentiation_metrics`
payload. Candidate Summary keeps the schema, status, principal position,
spacing, dimension, coverage, and collision fields, plus warning count. It does
not duplicate opening-level or pair-level details.

Analysis `0.6` preserves existing report fields and adds:

- schema, status, availability, warning, and missing-field distributions
- count, minimum, maximum, mean, median, population variance and standard
  deviation, coefficient of variation, p25, p75, p90, and unique-value count
- per-session, per-model, and per-prompt partitions
- session unique-value and all-equal/difference rates
- zero and near-zero variance diagnostics
- diagnostic Pearson correlations for selected potentially redundant fields

Correlation requires at least two finite pairs and is not interpreted as
quality or causality. Saved Score is never recalculated.

## Representative Verification

Production tests cover zero/one/multiple openings, centered and edge/outside
positions, equal/unequal/touching/overlapping spacing, multiple levels/walls,
equal and varied dimensions, mixed door/window input, unsupported walls,
unresolved levels, missing values, negative values, `null`, booleans, NaN,
infinity, duplicate/containment/multiple collision pairs, partial and
not-calculated outcomes, JSON round trips, deterministic ordering, Session and
Summary persistence, and unchanged Best Candidate selection.

## Existing 81-Candidate Reanalysis

The 27 saved sessions and 81 candidates were copied to an ignored analysis
directory; source JSON was not rewritten. Candidate JSON was available for 54
records. Differentiation Metrics were `COMPLETE` for 51 and `NOT_CALCULATED`
for 30. Among 17 comparable sessions, two contained at least one differing
Metric value:

- difference-session rate: `2 / 17` (`11.76%`)
- all-candidates-equal rate: `15 / 17` (`88.24%`)
- zero-variance observations: top-overflow count and duplicate-pair ratio
- near-zero-variance observations at threshold `1e-12`: none

Position, spacing, dimension, vertical-placement, wall-coverage, and normalized
overlap fields showed non-zero global variance where calculable. Global
variance mainly distinguishes prompts or footprints; it does not by itself
prove candidate discrimination inside a session.

## Policy 3 Design-Only Trials

All proposals remain offline-only with
`proposed_policy_version: 3.0-draft`, `design_only: true`,
`not_for_selection: true`, and `not_for_ranking: true`.

### Current Reduced Proposals

The current design-only trial definitions are:

1. Gate + Position / Spacing / Dimensions
2. Gate + Position / Spacing / Dimensions + Collision Diagnostic
3. Gate + Minimal Position / Spacing

The reduced proposals remove fixed assignment-completeness gates and the
potentially redundant wall-coverage component from trial Score inputs. The
third proposal intentionally limits the trial to two candidate-varying fields.
This is a design-only comparison change; production Score v2 is unchanged.

### Previous Trial Evidence

The previously reported trial used these superseded proposal definitions:

1. Gate + Spatial Geometry
2. Gate + Spatial Geometry + Collision Diagnostic
3. Gate + Data Integrity + Spatial Geometry

That previous existing-data trial scored 24 candidates in eight comparable
sessions.
All proposals removed 100-point concentration but retained a 100% top-score tie
rate and an 87.5% all-candidates-equal session rate. Only one of eight sessions
showed a proposed-score difference. Selected/highest agreement was 87.5%.
These are experimental values, not production Scores.

## Additional LM Studio Data

Seven local-only sessions added 21 candidates across six anonymous prompt IDs.
The primary model was `ministral-3-14b-instruct-2512`; one comparison session
used `qwen/qwen3.5-9b`. Four sessions (12 candidates) completed as
`VALID`/`COMPLETE` without repair. Nine candidates were `INVALID`: three were
not applicable for repair after model unavailability and six exhausted repair.
No successful repair occurred. Generated candidate, summary, session, and
analysis JSON stayed under ignored paths and were not committed.

All four comparable new sessions contained identical Metrics among their three
candidates. Their differentiation-session rate was `0 / 4`; the previous three
Policy 3 proposals had a 100% top-score tie rate and a 100%
all-candidates-equal rate. The result demonstrates repeatable calculation, but
not candidate discrimination.
The unavailable second-model run is an execution limitation, not a generalized
model-quality result.

Combined with the prior dataset, the analysis covered 34 sessions and 102
candidates across three reported local models plus legacy unreported records.
There were 63 `VALID` and 39 `INVALID` candidates, 21 comparable sessions, and
two sessions with Metric differences:

- differentiation-session rate: `2 / 21` (`9.52%`)
- all-candidates-equal rate: `19 / 21` (`90.48%`)
- every saved scored record remained at 100 points
- repair status: 63 `NOT_NEEDED`, 12 `FAILED`, 27 `NOT_APPLICABLE`
- differentiation status: 63 `COMPLETE`, 39 `NOT_CALCULATED`

The combined Metric set had 12 to 17 unique values for position and dimension
observations and 15 unique values for coverage variance/Gini. Top-overflow count
and duplicate-pair ratio remained zero-variance. Diagnostic correlations were
`0.45` for position variance versus wall concentration, `0.89` for coverage
variance versus count Gini, `0.31` for width CV versus area CV, and `0.79` for
overlap-pair ratio versus maximum overlap. These correlations indicate possible
redundancy only; they are not quality claims.

The cumulative targets were met: 102 candidates, 34 sessions, 21 comparable
sessions, 16 prompt IDs, and three reported local models. By model, all three
Gemma candidates and 30 of 42 Ministral candidates were `COMPLETE`; the 27 Qwen
candidates in the saved data were `NOT_CALCULATED`; 30 legacy unreported-model
candidates were `COMPLETE`. These partitions describe this local sample only.

On the combined data, the previous three Policy 3 proposals scored 36 candidates across
12 comparable sessions. Each produced 12 unique trial values and zero
100-point concentration, but every session retained a top-score tie. Eleven of
12 sessions had all candidates equal, so the difference-session rate was only
`1 / 12` (`8.33%`). Selected/highest agreement was `91.67%`; the one mismatch
is expected evidence that the design-only trial is not the current selector.

## Decision

**Adjust Metrics and revalidate before implementing Policy 3.**

The new observations expose real geometric variation, but current natural
generation still repeats identical layouts within most sessions. A proposed
Score difference is useful only when its geometric meaning can be explained;
floating-point noise or diversity alone is not quality. Collision remains a
warning/diagnostic candidate because false-positive policy has not been settled.
Repair remains outside these trial Scores to avoid double evaluation.

Production Score v2, version metadata, Best Candidate selection, and Ranking
remain unchanged. No saved JSON is migrated or assigned a guessed version.

## Next Phase

- collect more valid multi-model sessions with intentionally varied opening
  placement, spacing, dimensions, and wall assignment
- separate model/prompt effects from candidate-within-session variation
- review redundant and fixed Metrics before choosing Policy components
- define missing/PARTIAL gates before setting production weights
- retain collision as diagnostic until false-positive behavior is reviewed
- reconsider Policy 3 only after meaningful, repeatable within-session
  differences are observed

## 0.8 reduction update

The 99-candidate follow-up produced 14 comparable sessions and Metric
differences in 11. Position varied in 11 sessions, spacing in 3 of 11 sessions
where spacing was comparable, and width/height/area dispersion in 4/6/6
sessions. Policy 3 is reduced to position, spacing, and one dimension-dispersion
component. Collision remains warning-only; completeness is a gate/status. See
the [Policy 3 Readiness Report](policy_3_readiness_report.md).

## 0.9 shadow connection

Policy 3 shadow Score `3.0` consumes position, spacing, and dimension dispersion after
explicit validation, completeness, and version gates. Collision remains
warning-only, repair remains outside Score, and neither Score nor Metrics are
connected to Selection or Ranking. Its variance direction is not validated as
quality semantics; Metric schema and tolerance are unchanged. See the
[Policy 3 Shadow Score Report](policy_3_production_score_report.md).
