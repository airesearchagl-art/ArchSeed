# Policy 3 Quality Ground Truth and Shadow Score Validation

> Follow-up: Human Quality Review schema `1.0`, blind review workflow, and Analysis
> `0.11` are documented in the [Human Review Report](policy_3_human_review_report.md).
> Human review remains unperformed, so deterministic evidence is not represented as
> human judgment.

## Decision and scope

- base commit: `bf6586cb6bb5c8e59a18a6ac8df5b10da8525248`
- independent ground-truth contract: `1.0`
- offline analysis: `0.10`
- Policy v2: production/default
- Policy v3: explicit `SHADOW`, contract `3.0`, breakdown schema `3`
- human review: not performed
- Selection: disconnected; Ranking: not implemented

**Decision: B — the current Policy 3 formula requires redesign. Production
re-promotion is not ready.** Independent fixtures show that a candidate can
move from `ACCEPT` to `REJECT` while its v3 shadow total rises. This phase does
not modify the formula, add a production penalty/threshold, or connect Score to
Selection or Ranking.

## Independent rubric

The rubric evaluates operational geometry consistency, not architectural
beauty, use-specific quality, code compliance, prompt conformance, or
constructability. It does not copy the three v3 variance components into a
label and does not assume that uniformity or variation is intrinsically good.

| Label | Meaning |
| --- | --- |
| `ACCEPT` | Deterministic checks found no geometry/pathology requiring rejection or review. |
| `REVIEW` | Schema-valid geometry needs human/context review; no quality conclusion is inferred. |
| `REJECT` | Deterministic structural/reference/containment or collision pathology is present. |

The offline-only `1.0` record stores `schema_version`, `label`, deterministic
`reason_codes`, `notes`, `source`, `reviewer_type`, `created_at`,
`candidate_reference`, and `score_independent: true`. It is not added to
production Candidate JSON and does not migrate saved JSON.

Reason order is fixed:

1. `VALID_GEOMETRY`
2. `NO_OPENINGS_FOR_REVIEW`
3. `EXTREME_EDGE_PLACEMENT`
4. `IMPLAUSIBLE_DIMENSION`
5. `PARTIAL_OVERLAP_REVIEW`
6. `DUPLICATE_OPENINGS`
7. `OVERLAPPING_OPENINGS`
8. `OUT_OF_BOUNDS_OPENING`
9. `INCOMPLETE_REQUIRED_GEOMETRY`
10. `UNRESOLVED_WALL_REFERENCE`
11. `UNRESOLVED_LEVEL_REFERENCE`
12. `INTERNAL_INCONSISTENCY`

`source` separates `synthetic_fixture`, `offline_saved_candidate`, and
`manual_review`; `reviewer_type` separates `deterministic_fixture`, `human`,
and `hybrid`. No deterministic result is reported as human-reviewed.

## Acceptance criteria and fixture results

Partial non-containment overlap is `REVIEW`; complete or containment overlap is
`REJECT`. Touching edges alone are not overlap. Repeated dimensions and even
spacing are allowed, but neither is evidence of maximum quality. A legal zero-
opening model is `REVIEW`, because a use-specific need is unknown.

| Fixture | Validator | Label | v2 | v3 shadow | Primary result |
| --- | --- | --- | ---: | ---: | --- |
| exact duplicate | VALID | REJECT | 89 | 100.000000 | duplicate pathology |
| complete overlap | VALID | REJECT | 96 | 100.000000 | overlap pathology |
| containment overlap | VALID | REJECT | 89 | 90.897274 | overlap pathology |
| partial overlap | VALID | REVIEW | 89 | 99.365093 | human/context review |
| touching only | VALID | ACCEPT | 89 | 99.012396 | distinct from overlap |
| repeated dimensions, no collision | VALID | ACCEPT | 89 | 90.637134 | identical size allowed |
| perfectly even spacing | VALID | ACCEPT | 89 | 90.637134 | uniform spacing allowed |
| asymmetric valid placement | VALID | ACCEPT | 89 | 79.332535 | variation allowed |
| edge-near, in bounds | VALID | REVIEW | 85 | not scored | edge review trigger |
| out of bounds | INVALID | REJECT | not scored | not scored | containment failure |
| missing required geometry | INVALID | REJECT | not scored | not scored | incomplete geometry |
| unresolved wall | INVALID | REJECT | not scored | not scored | reference failure |
| unresolved level | INVALID | REJECT | not scored | not scored | reference failure |
| plausible mixed door/window | VALID | ACCEPT | 96 | not scored | valid mixed types |
| valid dimension variation | VALID | ACCEPT | 89 | 78.807502 | variation allowed |
| zero openings | VALID | REVIEW | 75 | not scored | use-specific intent unknown |

All 16 expected labels matched. Distribution was `ACCEPT 6`, `REVIEW 3`, and
`REJECT 7`. Nine fixtures had comparable numeric v3 totals. `REJECT` totals
ranged `90.897274–100`, while `ACCEPT` ranged `78.807502–99.012396`; the ranges
overlap. Two `REJECT` pathologies scored at or above the maximum scored
`ACCEPT` fixture. This relative definition avoids a fixed production threshold.
Relative range diagnostics found all 3 scored REJECT fixtures at or above the
minimum ACCEPT and all 5 scored ACCEPT fixtures at or below the maximum REJECT;
these are overlap-style cases, not classifier error claims.

Across 23 different-label fixture pairs, v3 ordering agreed in 2 (8.70%),
disagreed in 21 (91.30%), and tied in 0. `ACCEPT > REJECT` agreement was 1/15
(6.67%). These are ordinal diagnostics, not production Ranking.

## Manipulation and gaming

Ten one-variable-family transformations were evaluated from the same base:

| Change | Before → after v3 | Label | Inversion |
| --- | ---: | --- | --- |
| openings moved to the same position | 75.415616 → 93.095775 | ACCEPT → REJECT | yes |
| spacing variance moved toward zero | 75.415616 → 82.284891 | ACCEPT → ACCEPT | no |
| width unified | 75.415616 → 80.169509 | ACCEPT → ACCEPT | no |
| height unified | 75.415616 → 77.925226 | ACCEPT → ACCEPT | no |
| area unified | 75.415616 → 83.350249 | ACCEPT → ACCEPT | no |
| duplicate added | 75.415616 → 70.085523 | ACCEPT → REJECT | no |
| overlap added | 75.415616 → 71.397706 | ACCEPT → REVIEW | no |
| opening count reduced | 75.415616 → 89.168798 | ACCEPT → ACCEPT | no |
| opening count increased | 75.415616 → 68.231517 | ACCEPT → ACCEPT | no |
| variance lowered while collision introduced | 75.415616 → 100.000000 | ACCEPT → REJECT | yes |

The two inversions are recorded only in Analysis as
`SHADOW_SCORE_QUALITY_INVERSION`, `SHADOW_SCORE_LABEL_DISAGREEMENT`, and
`SHADOW_SCORE_PATHOLOGICAL_REWARD`. No production warning or collision penalty
was added.

## Broader saved VALID dataset

Ignored saved sessions were read without rewriting generated JSON. Candidate
paths were deduplicated and test-temporary sessions excluded.

- 122 unique VALID candidates; 105 ACCEPT, 15 REVIEW, 2 REJECT
- label source: 122 `offline_saved_candidate`; human: 0
- 73 candidates had numeric v3 totals
- 16 prompt partitions including `unreported` (15 reported prompt IDs)
- 8 generation conditions including `unreported`
- 2 reported model IDs plus `unreported`; the three-model VALID target was not met
- load failures: 0

| Label | Scored | v3 min / max / mean / median |
| --- | ---: | --- |
| ACCEPT | 56 | 67.184657 / 93.732914 / 82.644511 / 82.770843 |
| REVIEW | 15 | 77.345943 / 87.472830 / 80.264874 / 80.390638 |
| REJECT | 2 | 82.733839 / 82.733839 / 82.733839 / 82.733839 |

The ACCEPT and REJECT ranges overlap at `82.733839`. Across 982 comparable
different-label pairs, agreement was 655 (66.70%), disagreement 327 (33.30%),
and ties 0. ACCEPT/REJECT agreement was 56/112 (50%). This broader result does
not repair the decisive synthetic pathologies.
Relative range diagnostics counted 2 REJECT-at/above-minimum-ACCEPT and 28
ACCEPT-at/below-maximum-REJECT cases; no production threshold is inferred.

Model partitions were Gemma coder 30 (`27 ACCEPT / 3 REVIEW`), Ministral 62
(`48 ACCEPT / 12 REVIEW / 2 REJECT`), and 30 with model unreported. Qwen and
Gemma QAT saved outputs were INVALID and therefore do not satisfy the broader
VALID target. Results must not be generalized across models.

Generation-condition counts were baseline 11, moderate 11,
moderate-increment 8, candidate-index 6, moderate-candidate-index 4,
increment-seed 3, variation-axis 1, and unreported 78. Prompt partitions ranged
from 3 to 30 candidates; full per-partition denominators remain in the ignored
Analysis output.

## Blind review pack

An ignored, score-hidden pack of 25 representative saved candidates was
generated with candidate ID, model, prompt ID, generation condition, concise
geometry/opening summary, and warnings. It contains no candidate Score or
ground-truth label. Human review was not performed, so no human label or hybrid
claim is made.

## Analysis 0.10

`tools/analyze_policy3_ground_truth.py` adds offline fields for label/source
distributions, score by label, pairwise agreement/disagreement/ties,
pathological relative-high scores, quality inversions, manipulation cases,
ACCEPT/REJECT range overlap, unresolved REVIEW counts, and model/prompt/
condition partitions. Every result carries candidate and comparable-pair
denominators and keeps deterministic and human provenance separate.

No `score >= X` acceptance rule, ROC production cutoff, arbitrary target
variance, or production Ranking is created.

## Readiness decision and next phase

Current v3 fails the maintain-current-formula conditions:

- REJECT duplicate/overlap fixtures can receive 100
- two transformations worsen the label to REJECT while increasing Score
- fixture pairwise agreement is 8.70% and ACCEPT/REJECT ranges overlap
- the formula rewards mechanically lowered variance
- independent VALID coverage has only two reported successful model IDs

Policy v3 therefore requires redesign before another shadow validation.
Candidate directions only—not implemented here—are quality-oriented violation
features, target-free monotonic penalties, gate-driven architecture, neutral
baseline plus explainable penalties, and independent positive signals. Arbitrary
ideal variance/Gaussian targets, aesthetics proxies, LLM subjective judgment,
prompt-conditioned scoring, and unexplained constants remain excluded.

Required sequence remains: Score redesign → independent shadow validation →
production review → Selection shadow comparison → Selection connection decision
→ Ranking. Selection is not ready; Ranking remains deferred and unimplemented.

## Limitations

- labels are deterministic operational labels, not human architectural review
- edge and dimension triggers intentionally produce REVIEW rather than a
  definitive quality claim
- only 73/122 saved VALID candidates had comparable numeric v3 totals
- only two reported models produced the evaluated VALID subset
- prompt/use-specific quality and legal compliance were not assessed
- generated Analysis and review-pack JSON are ignored and not committed
