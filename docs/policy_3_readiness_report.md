# Candidate Diversity Validation and Policy 3 Readiness

> Shadow update: Policy 3 contract `3.0` is implemented only for explicit
> diagnostic use. Production promotion is deferred after pathological fixtures
> showed that duplicate/overlap candidates can receive maximum or near-maximum
> totals. See the [Policy 3 Shadow Score Report](policy_3_production_score_report.md).
> This document preserves the preceding design/readiness evidence.

## Scope and boundaries

- base commit: `b02262e5d8c9f3a11035493ea0599df67600aa94`
- Analysis version: `0.8`
- new experiment: 33 sessions / 99 candidates / 6 synthetic prompt IDs
- cumulative diversity dataset: 47 sessions / 141 candidates
- local model IDs: Ministral, Gemma QAT, Gemma coder, and Qwen 3.5 9B
- no external API, project data, or subjective LLM scoring was used

Production Score Policy v2, score metadata, Best Candidate selection order,
Validator rules, Repair Loop rules, Ranking, schemas, fingerprint
canonicalization, and the SketchUp importer are unchanged. All experiment and
analysis JSON remains ignored and is not committed.

## Experiment design

Every primary comparison used three candidates and paired the same model and
prompt. Six anonymous synthetic prompts covered few openings, many openings,
multiple openings on one wall, openings distributed across walls, mixed opening
widths, and an asymmetric long footprint. `candidate-index` is explicitly an
artificial diversity-inducing prompt condition; the six primary prompts are
general geometry requests.

The core matrix was baseline, moderate sampling (`temperature 0.7`, `top_p
0.9`), and moderate sampling plus increment seed. Candidate-index was tested on
Ministral and two Gemma model IDs; seed-only was a small subset; variation-axis
was one representative session.

## Condition results

Rates retain explicit candidate, session, or pair denominators in Analysis
JSON. Diversity-session rates exclude sessions with fewer than two available
fingerprints.

| Condition | Sessions / candidates | VALID | Malformed | Structural diverse sessions | Structural identical pairs | Metric-different pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline | 8 / 24 | 11/24 (45.83%) | 6/24 (25.00%) | 2/8 (25.00%) | 80.00% | 16.67% |
| moderate | 8 / 24 | 11/24 (45.83%) | 6/24 (25.00%) | 8/8 (100%) | 0.00% | 50.00% |
| moderate + increment | 8 / 24 | 8/24 (33.33%) | 6/24 (25.00%) | 4/4 comparable (100%) | 0.00% | 41.67% |
| candidate-index | 3 / 9 | 6/9 (66.67%) | 0/9 | 2/2 comparable (100%) | 16.67% | 55.56% |
| moderate + candidate-index | 3 / 9 | 4/9 (44.44%) | 0/9 | 2/2 comparable (100%) | 0.00% | 55.56% |
| increment seed only | 2 / 6 | 3/6 (50.00%) | 0/6 | 1/1 comparable (100%) | 33.33% | 33.33% |
| variation-axis | 1 / 3 | 1/3 (33.33%) | 0/3 | unavailable | unavailable | 66.67% |

Moderate sampling had seven repair successes from eight attempted candidates.
Baseline had zero successes from one attempt. Moderate+increment had zero
successes from four attempts. Repair is independent and remains outside Score.

## Paired baseline comparison

| Target | Pairs | Diversity improved / regressed / unchanged | VALID improved / regressed / unchanged | Repair-success delta | Malformed delta |
| --- | ---: | ---: | ---: | ---: | ---: |
| moderate | 8 | 4 / 0 / 4 | 0 / 0 / 8 | +7 | 0 |
| moderate + increment | 8 | 2 / 0 / 6 | 0 / 2 / 6 | 0 | 0 |
| candidate-index | 3 | 1 / 0 / 2 | 0 / 0 / 3 | 0 | 0 |
| moderate + candidate-index | 3 | 1 / 0 / 2 | 0 / 1 / 2 | 0 | 0 |
| increment seed only | 2 | 1 / 0 / 1 | 1 / 0 / 1 | +2 | 0 |
| variation-axis | 1 | 0 / 0 / 1 | 0 / 1 / 0 | 0 | 0 |

Unchanged pairs include model/prompt pairs with no comparable fingerprint; they
remain in the paired validity denominator but are not evidence of equality.

## Model and prompt observations

- Gemma coder: 24/24 VALID; 7/8 comparable sessions structurally diverse.
- Ministral: 20/30 VALID; 4/6 comparable sessions structurally diverse.
- Gemma QAT: 0/27 VALID because LM Studio returned HTTP 400 model-load failures.
- Qwen 3.5 9B: 0/18 VALID; all 18 responses lacked a JSON object and are counted
  as malformed. This is a model-specific result, not a general Qwen claim.

Structural differences appeared on four prompt IDs. The two Qwen-only prompt
IDs had no comparable fingerprints. Thus six prompts were executed, but valid
cross-prompt evidence is limited to four and cross-model structural evidence to
Ministral and Gemma coder.

## Generation strategy decision

- **Retain baseline as production default.** No default behavior change is
  justified by this local sample.
- **Adopt moderate sampling as an optional production condition.** It improved
  structural diversity in 4/8 pairs with no paired VALID regression or
  malformed increase. It is not default because evidence is uneven and
  server-default seed does not provide full replay.
- **Retain candidate-index and increment seed as experimental options.** Their
  samples are small; candidate-index explicitly changes prompt intent.
- **Reject moderate+increment as default.** It caused two paired VALID
  regressions and did not outperform moderate.
- **Do not decide variation-axis from n=1.** It remains experimental.

Diversity is an observation, not proof of quality.

## Metric reduction

| Classification | Metrics |
| --- | --- |
| Policy 3 candidates | position, spacing, dimension dispersion |
| Gate/status | structural validity, required Metrics calculable/COMPLETE, opening geometry completeness, wall assignment coverage, level reference coverage |
| Warning only | duplicate/overlap and normalized collision diagnostics |
| Observation only | footprint perimeter, perimeter-to-area ratio, compactness, aspect deviation, opening distribution, vertical placement, wall coverage balance |
| Redundant | wall coverage balance versus opening distribution; individual width/height/area dispersion values after forming one dimension component |
| Fixed in this dataset | opening geometry completeness, wall assignment coverage, level reference coverage; top-overflow count |
| Insufficient data | collision policy, PARTIAL/missing behavior beyond the deterministic gate, scale-dependent footprint observations |

Within 14 comparable sessions, position varied in 11 (78.57%), spacing in 3 of
11 spacing-comparable sessions (27.27%), and width/height/area dispersion in
4/6/6 sessions. Collision ratios varied in one session. These support three
interpretable candidates but do not establish weights or quality direction.

## Policy 3 design-only trials

| Proposal | Scored / comparable | Unique | Min / max / mean / median / stddev | 100 points | Top tie | All equal | Difference | Selected/highest |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| A Minimal Spatial | 35 / 11 | 24 | 66.994 / 88.456 / 80.598 / 80.110 / 4.974 | 0% | 36.36% | 18.18% | 81.82% | 63.64% |
| B Spatial + Dimensions | 35 / 11 | 24 | 69.449 / 86.204 / 81.460 / 82.659 / 3.826 | 0% | 36.36% | 18.18% | 81.82% | 63.64% |
| C Conservative Gate + Spatial | 35 / 11 | 24 | 66.994 / 88.456 / 80.598 / 80.110 / 4.974 | 0% | 36.36% | 18.18% | 81.82% | 63.64% |

A and C are identical because every scored record had COMPLETE differentiation
Metrics. Missing/PARTIAL candidates are not scored, collision is warning-only,
and repair is outside Score. Selected/highest disagreement is expected because
the production selector remains generation order and trials are disconnected.

## Readiness and Ranking decision

**Superseded decision:** this review considered production implementation
conditionally ready, but the subsequent shadow implementation exposed an
unvalidated `lower variance = higher score` preference. Production promotion
is now deferred. Policy v2 remains production and Policy 3 remains explicit
shadow-only without Selection connection.

**Ranking: defer until after Policy 3 semantics are independently justified and
a separate Selection connection review succeeds.** Ranking is not implemented.

## Limitations and next phase

- targets were met at 33 new sessions and 99 candidates
- only 14 sessions were fingerprint-comparable because invalid outputs have no fingerprints
- two prompt IDs were Qwen-only and produced no valid record
- Gemma behavior differed completely by exact local model ID
- results are not generalized beyond tested model/prompt/condition pairs
- next: freeze the optional moderate contract, specify Policy 3 metadata without
  changing Score v2, implement Policy 3 without Selection connection, and rerun
  distributions before any Ranking work

## 0.10 quality-ground-truth validation

The next phase completed an independent operational rubric, 16 labeled
fixtures, 10 manipulation cases, and a 122-candidate saved VALID analysis.
Duplicate and complete-overlap fixtures were `REJECT` at v3 `100`; two
ACCEPT-to-REJECT changes increased Score. Current Policy 3 therefore requires
redesign and cannot re-enter production validation yet. The three-model VALID
target was not met: two reported model IDs produced the evaluated VALID subset,
so no cross-model generalization is made. See the
[Policy 3 Quality Ground Truth Report](policy_3_quality_ground_truth_report.md).
