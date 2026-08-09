# Policy 3 Metrics Foundation Report

> Historical foundation report: Candidate Quality Metrics schema `2.0` is now
> the completeness gate for explicit Policy 3 shadow Score `3.0`; its schema is
> unchanged. See the
> [Policy 3 Shadow Score Report](policy_3_production_score_report.md).

## Status

This report records the production Candidate Quality Metrics foundation and
design-only Policy 3 trials completed from base commit
`21669f7e21139a5060404ccfbff7f18fdc72a257`.

Policy 3 is not implemented. Production Score Policy v2, Score metadata, Best
Candidate selection (`VALID`, then no repair, then generation order), and
Ranking are unchanged. These Metrics do not guarantee regulatory compliance or
architectural quality.

## Metric Schemas

- `candidate_quality_metrics_schema_version`: `2.0`
- `geometry_quality_metrics_schema_version`: `1.0`
- `footprint_quality_metrics_schema_version`: `1.0`
- Opening Metrics remain independently versioned at `1.0`.

These versions are independent of Quality Score, scoring policy, and breakdown
schema versions. Legacy saved JSON is not migrated and missing versions are not
inferred.

## Production Metrics

| Metric | Formula / source | Unit | Status rule |
| --- | --- | --- | --- |
| `footprint_perimeter_mm` | `2 * (width + depth)` | mm | Positive finite width and depth |
| `perimeter_to_area_ratio_per_mm` | `perimeter / area` | 1/mm | Positive finite area; scale-dependent |
| `normalized_compactness` | `4 * pi * area / perimeter^2` | dimensionless | Observation only |
| `footprint_aspect_deviation` | `abs(log(long side / short side))` | dimensionless | Observation only |
| `opening_geometry_completeness_ratio` | complete records / openings | ratio | Empty openings produce `1.0` |
| `wall_assignment_coverage_ratio` | supported walls / openings | ratio | north, south, east, west |
| `level_reference_coverage_ratio` | resolved levels / openings | ratio | Existing name/index rules |
| wall-side summary | count and nominal width by wall | count / mm | Observation only |

The rectangle-only schema makes bounding-box fill ratio constantly `1.0`, so it
is excluded. Perimeter-to-area ratio is not Score-ready without scale handling.
Compactness and aspect deviation are strongly redundant for rectangles.

When an explicit openings array is empty, completeness and reference coverage
ratios are `1.0` because no opening record is incomplete or unresolved. This is
only an empty-set data-completeness definition: it does not assert that
openings exist, assess opening quality, or contribute to Score.

## Status And Warnings

Overall and component status use `COMPLETE`, `PARTIAL`, or `NOT_CALCULATED`.
Missing or invalid values are never guessed. `missing_fields` is deterministic.

Warning codes:

- `FOOTPRINT_GEOMETRY_UNAVAILABLE`
- `FOOTPRINT_GEOMETRY_DEGENERATE`
- `OPENING_GEOMETRY_INCOMPLETE`
- `UNSUPPORTED_WALL_REFERENCE`
- `UNRESOLVED_LEVEL_REFERENCE`

Warnings are observations, not Validator errors or Score penalties.

## Session, Summary, And Analysis

Every generated candidate records `candidate_quality_metrics`; Summary retains
it for every candidate. Stdout shows status and key values without changing
generation order or selection.

Analysis `0.5` preserves prior fields and adds schema/status distributions,
absent/null/malformed counts, descriptive statistics, constant/zero-variance
observations, session/model/prompt/schema partitions, and diagnostic Pearson
correlations. Correlation is null with fewer than two finite pairs or zero
variance and is not interpreted as causation or quality.

`reanalyze_policy3_metrics.py` enriches copies of saved sessions from referenced
candidate JSON. It never rewrites source sessions or recalculates saved Score.

## Fixtures

Tests cover square, elongated, zero, negative, null, boolean, NaN, and infinity
footprints; empty, complete, incomplete, unsupported-wall, unresolved-level,
and mixed openings; invalid candidates; deterministic serialization;
Session/Summary persistence; and selection isolation.

## Offline Reanalysis

Saved data was copied and enriched offline. No generated/session file is
tracked by Git.

- baseline: 17 sessions / 51 candidates
- additional saved data: 10 sessions / 30 candidates
- combined: 27 sessions / 81 candidates
- explicit local models: 3, plus legacy unreported records
- explicit anonymous prompts: 8, plus legacy unreported records
- Metric status: `COMPLETE` 51, `NOT_CALCULATED` 30
- raw repair status: `NOT_NEEDED` 51, `FAILED` 6, `NOT_APPLICABLE` 24
- natural `PARTIAL` and repair-success records: 0
- comparable sessions: 17
- sessions with any new-Metric difference: 0

| Metric | Count | Min | Max | Mean | Std dev | Unique |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| perimeter mm | 51 | 10800 | 42000 | 26517.6471 | 7326.3614 | 6 |
| perimeter/area 1/mm | 51 | 0.000388889 | 0.0015 | 0.00067549 | 0.00024188 | 6 |
| compactness | 51 | 0.753982 | 0.778907 | 0.768493 | 0.005899 | 4 |
| aspect deviation | 51 | 0.182322 | 0.405465 | 0.291545 | 0.050152 | 4 |
| opening completeness | 51 | 1 | 1 | 1 | 0 | 1 |
| wall assignment coverage | 51 | 1 | 1 | 1 | 0 | 1 |
| level reference coverage | 51 | 1 | 1 | 1 | 0 | 1 |

Diagnostic correlations were `-0.9943` for aspect ratio versus compactness,
`0.9988` for aspect ratio versus aspect deviation, and `-0.7631` for footprint
area versus perimeter-to-area ratio. Opening correlations were not calculated
because observed inputs were constant.

## Policy 3 Design-Only Trials

Trial metadata records `design_only: true`,
`proposed_policy_version: 3.0-draft`, `not_for_selection: true`,
`not_for_ranking: true`, and source Metric schema versions. No formal Score is
saved.

Three alternatives were exercised:

1. Gate + Geometry Continuous
2. Gate + Geometry + Data Integrity
3. Gate + Warning Penalty

All removed global 100-point concentration and produced four or five unique
trial values. All had a zero percent within-session difference rate across 17
comparable sessions. Differences were prompt/footprint differences, not
candidate discrimination.

## Decision

**Adjust additional Metrics and revalidate before Policy 3 implementation.**

The foundation is deterministic and explainable, but current inputs do not
distinguish candidates inside a session. Compactness and aspect deviation
should not both be scored without resolving redundancy. Perimeter-to-area ratio
needs scale handling. The three opening-assignment ratios remain outside Score
until varied natural data exists. Collision warnings retain false-positive risk.

Ranking stays blocked. Score remains disconnected from Best Candidate selection.

## Next Phase

- collect natural `PARTIAL`, repair-success, unsupported-wall, and unresolved
  level outcomes
- add deterministic candidate-varying geometry observations
- avoid compactness/aspect double evaluation
- normalize or exclude scale-dependent perimeter-to-area ratio
- rerun session-level variance and design-only trials
- define Policy 3 only after multiple sessions show meaningful differences

The next production observation family is documented in the
[Candidate Differentiation Metrics Report](candidate_differentiation_metrics_report.md).
It adds opening position, spacing, dimension, vertical-placement, wall-coverage,
and normalized collision observations without changing Score v2. Offline
reanalysis found Metric differences in only two of 17 comparable saved sessions;
Policy 3 therefore remains design-only pending further Metric and data review.

After adding local LM Studio data, the combined dataset reached 34 sessions and
102 candidates. Only two of 21 comparable sessions differed by the new Metric
family, and the design-only proposals differed in one of 12 fully scored
sessions. This reinforces the existing decision: adjust Metrics and revalidate
before production Policy 3 work.

## 0.8 readiness update

New paired generation produced within-session variance across multiple prompts
and two valid-producing local models. Completeness ratios remained fixed and
are gates, footprint observations remain observational, and collision stays
warning-only. Policy 3 production is now **conditionally ready to start** with
position, spacing, and dimension dispersion, while disconnected from Selection.
See the [Policy 3 Readiness Report](policy_3_readiness_report.md).
