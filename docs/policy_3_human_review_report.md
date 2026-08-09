# Policy 3 Human Review Ground Truth Workflow

## Decision and scope

- base commit: `f5a5450d85373fbaf530f1023a50623a42e0ae4f`
- Human Quality Review schema: `1.0`
- blind review pack schema: `1.0`
- analysis: `0.11`
- Policy v2: production/default
- Policy v3: explicit `SHADOW`; formula unchanged
- human reviewers / reviews / reviewed candidates: `0 / 0 / 0`
- Selection: disconnected; Ranking: not implemented

Human review was not performed in this implementation session. No LLM output or
deterministic rule is represented as human judgment. Production re-promotion remains
**not ready**: human review, Score redesign, and a new shadow validation are required.

## Review contract

Each review is stored separately from deterministic Ground Truth with
`schema_version`, `review_id`, `candidate_reference`, anonymous `reviewer_id`,
`reviewer_type`, `review_round`, `label`, ordered `reason_codes`, `confidence`,
`notes`, `score_visible`, and `created_at`. Labels are `ACCEPT`, `REVIEW`, and
`REJECT`; confidence is `LOW`, `MEDIUM`, or `HIGH`. `score_visible` must be
`false`. Reviewer IDs must use anonymous `reviewer_*` identifiers.

Adjudication is a new `reviewer_type: adjudicated` record with at least two
`source_review_ids`. It never overwrites original human reviews.

Shared deterministic/human reason codes are `VALID_GEOMETRY`,
`DUPLICATE_OPENINGS`, `OVERLAPPING_OPENINGS`, `OUT_OF_BOUNDS_OPENING`,
`IMPLAUSIBLE_DIMENSION`, `INCOMPLETE_REQUIRED_GEOMETRY`,
`UNRESOLVED_WALL_REFERENCE`, `UNRESOLVED_LEVEL_REFERENCE`,
`EXTREME_EDGE_PLACEMENT`, and `INTERNAL_INCONSISTENCY`. Human-only codes are
`SPACING_REQUIRES_REVIEW`, `DIMENSION_REQUIRES_REVIEW`,
`PLACEMENT_REQUIRES_REVIEW`, and `INSUFFICIENT_INFORMATION`.

## Rubric and blind protocol

Review only internal geometry consistency, natural containment of openings in walls,
duplicate/overlap problems, obvious placement/spacing/dimension failures, required
geometry completeness, and whether manual review remains necessary. Do not evaluate
design aesthetics, regulation, structure, cost, constructability, use optimization,
or real-project quality.

The 25-candidate pack exposes a blind ID, candidate reference, footprint dimensions,
level/opening counts, wall assignment, opening type/dimensions/sill/offset, and
non-Score warnings. It excludes v2/v3/component Scores, selection/highest status,
model, prompt, generation condition, prior labels, and deterministic Ground Truth.
Joining to Score happens only after review import.

Generated JSON and Markdown remain ignored and must not be committed. Offline flow:

```powershell
python tools/analyze_policy3_ground_truth.py "draft_sessions/**/*.candidates.session.json" --output draft_sessions/policy3-ground-truth.analysis.json --review-pack draft_sessions/human-quality.review-pack.json
python tools/manage_human_quality_reviews.py export-markdown draft_sessions/human-quality.review-pack.json draft_sessions/human-quality.review-form.md
python tools/manage_human_quality_reviews.py validate draft_sessions/human-quality.reviews.json
python tools/analyze_human_quality_reviews.py "draft_sessions/**/*.candidates.session.json" --review-pack draft_sessions/human-quality.review-pack.json --reviews draft_sessions/human-quality.reviews.json --output draft_sessions/human-quality.analysis.json
```

The review JSON document is `{ "schema_version": "1.0", "reviews": [...] }`.
Malformed versions, labels, reason codes, candidate references, duplicate review IDs,
non-anonymous reviewers, and `score_visible: true` fail explicitly without coercion.

## Analysis 0.11 and current evidence

Analysis `0.11` reports sample/reviewer/review/unreviewed counts and denominators,
label/confidence distributions, deterministic-vs-human confusion, exact/adjacent/
severe disagreement, reason-code Jaccard agreement, confidence-stratified agreement,
reviewer agreement, Score distributions by resolved human label, range overlap,
pairwise order, and relative high-Score REJECT / low-Score ACCEPT cases.

Current human-only results are intentionally empty:

| Diagnostic | Result |
| --- | --- |
| reviewer count | 0 |
| reviewed candidates | 0 of 25 target |
| ACCEPT / REVIEW / REJECT | 0 / 0 / 0 |
| LOW / MEDIUM / HIGH | 0 / 0 / 0 |
| deterministic vs human agreement | not evaluated |
| severe disagreement / confusion matrix | 0 / all cells 0; denominator 0 |
| reviewer agreement | not evaluated: no human reviews |
| v3 Score by human label / pairwise | not evaluated |
| high-Score REJECT / low-Score ACCEPT | 0 / 0; no joined labels |

Neither deterministic Ground Truth nor human review is treated as absolute truth.
For multiple human reviews, a unanimous label or a separate adjudicated record is
required before Score-label analysis; unresolved disagreements are excluded and listed.

## Quality signals and redesign requirements

- strong negative: duplicate, complete/containment overlap, out-of-bounds,
  unresolved references, incomplete geometry, internal inconsistency
- weak negative: extreme edge placement and human spacing/dimension/placement concerns
- gate candidate: validity, required geometry completeness, reference resolution
- warning only: partial overlap and collision severity pending human validation
- neutral observation: position, spacing, and dimension dispersion
- insufficient evidence: positive rewards and aesthetic/use quality

The next Score design must be quality-oriented, target-free, explainable,
deterministic, neutral-baseline based, resistant to manipulation and missingness, and
prefer monotonic negative penalties so pathologies cannot be rewarded. Scale behavior
must be documented and human-label agreement must improve. No arbitrary target
variance, formula, threshold, Selection coupling, or Ranking coupling is introduced.

## Manual review and next phase

For a five-candidate usability pilot, select exactly five source blind IDs and
generate an ignored pilot pack, checkbox Markdown form, and unreviewed JSON template:

```powershell
python tools/manage_human_quality_reviews.py prepare-pilot `
  draft_sessions/human-review-pilot/source-25.review-pack.json `
  draft_sessions/human-review-pilot/pilot-5.review-pack.json `
  draft_sessions/human-review-pilot/pilot-5.review-form.md `
  draft_sessions/human-review-pilot/pilot-5.review-template.json `
  --blind-id blind_001 --blind-id blind_004 --blind-id blind_016 `
  --blind-id blind_019 --blind-id blind_022
```

The command requires five unique IDs, preserves their requested order, assigns
`HR-PILOT-001` through `HR-PILOT-005`, and leaves `label`, `confidence`, and
`created_at` null. The resulting template is intentionally invalid for import until a
human completes all required review fields. No review result is inferred.

1. Export the canonical 25-item JSON and Markdown without opening Score reports.
2. Assign at least 20 items per anonymous reviewer; prefer two reviewers over the same
   20+ candidates.
3. Validate and import each review file offline; preserve original records.
4. If reviewers differ, add a separate adjudication record with source IDs.
5. Run Analysis 0.11 only after closing review, then join v3 shadow Scores.
6. Use the evidence to specify a new Score in a separate PR, validate it in shadow,
   and hold a separate production review.

Selection is not ready and still uses VALID/no-repair/generation order. Ranking remains
deferred and unimplemented. Limitations are zero human reviews, no inter-reviewer
sample, no real-project data, and no claim beyond the restricted geometry rubric.
