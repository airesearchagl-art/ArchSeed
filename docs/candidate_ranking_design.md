# Candidate Ranking Design Preconditions

## 0.11 human-review preparation decision

Human Quality Review schema `1.0` and a score-hidden 25-item workflow are available,
but no human review has yet been performed. Analysis `0.11` therefore reports zero
human labels and does not infer agreement or thresholds. Policy v3 must be redesigned
and independently revalidated before any Selection proposal; Ranking remains deferred
and unimplemented. See the
[Policy 3 Human Review Report](policy_3_human_review_report.md).

## 0.9 shadow-score decision

Policy 3 Score `3.0` remains shadow-only and is disconnected from Selection.
On the same 49 candidates and 16 comparable
sessions, offline reevaluation reduced 100-point concentration from 79.59% to
0%, top-score ties from 87.50% to 50.00%, and all-equal sessions from 81.25%
to 37.50%. Those distribution changes do not prove quality correctness.
Duplicate/overlap fixtures can score 100 or near 100 because lower variance is
rewarded, so production promotion and Selection validation are deferred.
Ranking remains deferred. See the
[Policy 3 Shadow Score Report](policy_3_production_score_report.md).

## 0.10 independent-label decision

Policy 3 failed independent fixture ordering: agreement was 2/23 (8.70%), and
two manipulations moved from `ACCEPT` to `REJECT` while increasing v3. The
formula must be redesigned and revalidated before a production review. These
diagnostics are not Ranking, do not alter Best Candidate Selection, and do not
define a threshold or tie-breaker. See the
[Policy 3 Quality Ground Truth Report](policy_3_quality_ground_truth_report.md).

## Current State

ArchSeed currently selects the best candidate in this order:

1. Final validation status is `VALID`.
2. A candidate that required no repair is preferred.
3. Earlier generation order breaks ties.

Candidate Quality Score is observational and is not used for selection. The
score analysis CLI reads saved score fields without regenerating or rescoring
candidates.

The legacy real-data baseline contained 9 `VALID`, `COMPLETE` candidates and all
scored 100. [Candidate Quality Score Policy v2](candidate_score_policy_v2.md)
is implemented with versioned weighted components. Its first comparable
real-data run also produced 9 `VALID`, `COMPLETE` candidates that all scored
100. Every v2 component had zero point variance. See
[Score Policy v1/v2 Distribution Comparison](score_policy_v1_v2_distribution.md).

Ranking remains deferred because Policy v2 did not improve score concentration
or session ties in the tested dataset. Scores from different major policy
versions must not be directly compared.

The design-only
[Score Policy Adjustment Study](candidate_score_policy_v2_1_design.md) compares
three alternatives against anonymous fixtures and the saved Policy v2 dataset.
It recommends a gate-plus-continuous architecture for further metric
development, while classifying the semantic change as a potential Policy 3.0
rather than an in-place Policy v2 adjustment. No proposal is implemented.
Proposals A and B distinguished the three prompts but did not break ties inside
any saved session; Proposal C retained full concentration.

The subsequent
[Additional Candidate Quality Metrics Design](candidate_quality_metrics_extension_design.md)
found that opening distribution varied across prompts, while every prototype
Metric still had one unique value inside each saved session. Duplicate,
overlap, bounds, and compactness observations were constant in that dataset.
Ranking therefore remains blocked.

The expanded
[Opening Metrics Validation Report](opening_metrics_validation_report.md)
contains 17 sessions and 51 candidates. Only one of seven comparable sessions
showed a collision severity difference and no comparable session showed a
distribution difference. This does not satisfy the discrimination evidence
needed for Policy 3.0 or Ranking, so the current selector remains unchanged.

## Metrics To Review Before Ranking

- Rate of candidates scoring 100.
- Number of unique scores.
- Top-score tie rate within sessions.
- Sessions where every scored candidate is equal.
- Agreement between the selected candidate and the highest-score candidate.
- Distribution of `COMPLETE`, `PARTIAL`, and `NOT_CALCULATED` score statuses.
- Candidate warning rate and repeated warning messages.
- Frequency and contribution of each score breakdown component.

These observations measure the current score's discrimination and data quality.
They do not measure regulatory compliance or prove architectural quality.

## Decision Conditions

No numerical threshold for adopting ranking is defined yet because sufficient
representative data has not been collected. Before ranking is implemented,
review the score distribution across varied prompts, candidate counts, repair
outcomes, and local models. Define acceptance thresholds in a separate proposal.
The replacement policy must also demonstrate more than one score within
representative sessions, non-zero variance in meaningful quality components,
and behavior for repaired and `PARTIAL` records before score-based selection is
considered.

TODO:

- Define the minimum dataset size and prompt diversity.
- Decide acceptable score concentration and tie rates.
- Decide acceptable `PARTIAL` and warning rates.
- Review whether current point weights provide useful discrimination.
- Document migration behavior before changing a scoring policy.

## Future Comparison Rules

The following are design questions, not implemented rules:

- Whether validation status must always rank above score.
- Whether `COMPLETE` should rank above `PARTIAL`.
- Whether `PARTIAL` candidates should be excluded from ranking.
- Whether no-repair status should rank above score.
- Whether generation order should remain the final score tie-breaker.
- Whether candidates created by different score versions can be compared.

## Score Versioning

Analysis reports use `analysis_version: "0.4"`. Legacy Candidate Quality Score
records without explicit version metadata remain `unversioned`; the analyzer
does not infer a version or rewrite saved data. Policy v2 records explicit score
version, scoring policy, and breakdown schema metadata. Analysis separates
records into version partitions and treats a combined mixed-group distribution
as diagnostic only.

The current selector remains unchanged, and score is not used for selection.
Additional deterministic metrics, a new score policy implementation, and a new
distribution review are required before a separate Ranking Policy can be
considered.

Policy 3 foundation trials remain design-only. They removed global 100-point
concentration but produced no within-session differences across 17 comparable
sessions. Ranking remains blocked pending Metric adjustment and revalidation.
See the
[Policy 3 Metrics Foundation Report](policy_3_metrics_foundation_report.md).

Candidate Differentiation Metrics add deterministic within-session observations,
but the initial offline evidence remains insufficient for Ranking. See the
[Candidate Differentiation Metrics Report](candidate_differentiation_metrics_report.md).
Score is still not used by selection, and no Ranking order or threshold is
introduced by that work.

The combined 102-candidate review produced differentiation in only two of 21
comparable sessions. All 12 fully scored design-only Policy 3 sessions retained
top-score ties. Ranking therefore remains blocked; the current selector is the
only production ordering.

## 0.8 timing decision

The new design-only trials reduced all-equal sessions to 18.18% of 11 comparable
sessions, but Ranking is still deferred. The subsequent Policy 3 contract stays
shadow-only until its quality semantics and pathological behavior are resolved.
No Ranking order, threshold, or tie-breaker is introduced. See the
[Policy 3 Readiness Report](policy_3_readiness_report.md).
