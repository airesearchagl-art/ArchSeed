# Candidate Generation Diversity Report

## Status And Boundaries

- Generation metadata schema: `1.0`
- Candidate fingerprint schema: `1.0`
- Fingerprint canonicalization version: `1.0`
- Analysis report version: `0.7`
- Hash: SHA-256
- Production Score Policy: unchanged v2
- Best Candidate selection: `VALID`, no repair, generation order
- Ranking: not implemented

This change improves local LM Studio generation observability and permits
explicit diversity experiments. Fingerprints and generation settings are not
quality claims and are not used by Score, selection, validation, or Ranking.

## Confirmed Baseline Conditions

Before this change, each candidate request in a session used the same prompt and
payload. The example config supplied `temperature: 0`; candidate index, seed,
`top_p`, `top_k`, `min_p`, repeat penalty, response format, and stop sequences
were not sent. Unsent fields were therefore server defaults. ArchSeed does not
infer LM Studio's internal seed, cache, scheduler, or model implementation.

The default CLI behavior remains compatible: config temperature, no seed,
server-default `top_p`, and identical prompts. Repair requests retain their
existing config-driven behavior; diversity overrides apply only to initial
candidate generation.

## Generation Options And Metadata

`generate_candidates_with_lmstudio.py` adds:

- `--temperature 0..2`
- `--top-p (0, 1]`
- `--seed <integer>`
- `--seed-strategy server-default|fixed|increment|explicit-list`
- `--seed-list <comma-separated integers>`
- `--candidate-variation-strategy identical|candidate-index|variation-axis`

For `increment`, candidate `i` uses
`candidate_seed = base_seed + candidate_index - 1`. `explicit-list` requires
exactly one seed per candidate. `server-default` sends no seed. The variation
axis cycles deterministically through wall distribution, asymmetric placement,
opening dimensions, spacing, and wall allocation. These instructions preserve
the requested building intent and do not ask the model to assign quality.

Session and Summary JSON store effective values and their source (`config`,
`cli_override`, `derived_cli`, `server_default`, or `not_sent`). They do not
store credentials or local absolute config paths.

## Fingerprints

- Raw fingerprint hashes the complete canonical JSON. Opening order and project
  metadata therefore remain observable.
- Structural fingerprint includes schema/units and building geometry but omits
  project metadata. Opening objects are sorted canonically, so array order alone
  does not create structural diversity. Exact numeric geometry remains intact.
- Coarse fingerprint records footprint shape class, level count, and
  level/wall/type opening topology. It deliberately ignores exact opening
  dimensions and positions and is diagnostic only.

All maps are key-sorted and encoded as UTF-8 JSON without NaN or infinity.
`near_square` means aspect ratio at most `1.1`, `rectangular` at most `2.0`, and
larger ratios are `elongated`. Missing or invalid data is not guessed;
fingerprinting becomes `NOT_CALCULATED` with a warning.

## Analysis 0.7

Analysis 0.7 preserves prior report fields and adds per-session, per-model,
per-prompt, and per-generation-configuration observations:

- unique raw, structural, and coarse fingerprint counts
- diversity rates and identical unordered-pair counts
- fingerprint schema distribution
- structural-fingerprint versus Differentiation Metrics same/different counts

Pair counts are unordered and exclude self-pairs. The report keeps total record
pairs separate from fingerprint-comparable pairs, and identical-pair rates use
only pairs where both fingerprints are available. Diversity is `1.0` for one
available candidate; for larger groups it is `(unique - 1) / (count - 1)`.
Missing saved fingerprints remain unavailable unless an explicit ignored-path
reanalysis copy is created. Saved Score is never recalculated.

## Experiment Matrix

Use anonymous prompt IDs and ignored output paths. A comparable five-condition
matrix is:

1. baseline: config temperature, server-default seed, identical prompt
2. fixed/increment seed: same prompt and temperature
3. moderate sampling: explicit temperature and `top_p`, no seed
4. moderate sampling plus increment seed
5. moderate sampling plus `variation-axis`

Example:

```powershell
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3 --repair-attempts 1 --model "ministral-3-14b-instruct-2512" --prompt-id "diversity-office-01" --temperature 0.7 --top-p 0.9 --seed 1000 --seed-strategy increment --candidate-variation-strategy variation-axis --summary-json draft_sessions/diversity-office-01.summary.json
```

Model behavior must be reported per model and condition. A validity or repair
regression is not acceptable evidence of useful diversity. Generated candidate,
session, summary, and analysis JSON remain excluded from Git.

## Metric Reduction And Policy 3

Current evidence should classify Metrics before any scoring change:

- fixed or near-fixed observations are not useful ranking components
- highly redundant observations should not be double-counted
- invalid-only diagnostics remain gates or warnings
- candidate-varying position, spacing, and dimension observations are the main
  continuous candidates
- collision remains a separate diagnostic until false-positive behavior is
  settled

Future design-only Policy 3 trials should compare at least: (A) position,
spacing, and dimensions; (B) those components plus collision; and (C) a minimal
two- or three-component subset chosen from observed non-redundant variance.
No production Policy 3, Score connection, Best Candidate selection change, or
Ranking is included here.

## Local Validation Evidence

The implementation run added seven three-candidate sessions (21 records) using
one anonymous office prompt across three local models. This is below the planned
45-new-candidate and eight-prompt target because local generation required about
3 to 14 minutes per session and one condition timed out at the command boundary.
The completed session was still saved by the child process. The shortfall is an
execution limit, not evidence about untested prompts.

| Model / condition | Final VALID | Repair succeeded | Unique raw / structural / coarse |
| --- | ---: | ---: | ---: |
| Ministral baseline (`temperature 0`) | 3/3 | 0 | 2 / 2 / 1 |
| Ministral increment seed (`temperature 0`) | 3/3 | 0 | 1 / 1 / 1 |
| Ministral sampling (`0.7`, `top_p 0.9`) | 3/3 | 0 | 3 / 3 / 3 |
| Ministral sampling + increment seed | 1/3 | 0 | 1 / 1 / 1 |
| Ministral sampling + variation axis | 2/3 | 0 | 2 / 2 / 2 |
| Qwen 3.5 9B sampling | 0/3 | 0 | 0 / 0 / 0 |
| Gemma coder sampling | 3/3 | 2 | 3 / 3 / 3 |

The evidence supports moderate sampling as the strongest tested diversity
condition for Ministral, while seed-only generation did not help in this run.
Variation-axis prompting and the Gemma run increased diversity but also increased
invalid or repair-dependent results. Qwen produced no comparable valid candidate
in this run. These are model/run observations, not general model rankings.

Explicit reanalysis of same-day saved sessions covered 14 sessions / 42 records.
Candidate JSON was available and VALID for 27 records. Five sessions showed raw
and structural diversity; three showed coarse diversity. The 14 sessions contain
42 total within-session record pairs, of which 25 had fingerprints on both
candidates. Among comparable pairs, 14 were raw/structural-identical (`56%`) and
18 were coarse-identical (`72%`); unavailable fingerprints are reported
separately rather than treated as equal. The same data
contained 27 COMPLETE scores and 15 NOT_CALCULATED scores, with 25 `NOT_NEEDED`,
2 `SUCCEEDED`, 10 `FAILED`, and 5 `NOT_APPLICABLE` repair statuses.

Candidate Differentiation Metrics remained constant for assignment-completeness
ratios and collision-related fields in this sample. The reduced design-only
Policy 3 proposals therefore exclude fixed completeness ratios and redundant
wall coverage, retain position/spacing/dimensions, test collision separately,
and include a minimal position/spacing proposal. Production Policy v2 is not
changed or re-run as a selector.

## Next Decision

Use fingerprint diversity together with validity, repair, malformed output, and
Metric variance. Proceed to Policy 3 design only if diversity is repeatable
across multiple prompts/models and does not materially degrade validity. Current
evidence remains insufficient because only one new prompt was completed across
the condition matrix and validity regressed in several conditions. A
fingerprint difference alone does not establish architectural quality,
regulatory compliance, or a better candidate.

## 0.8 validation update

The follow-up executed 33 sessions / 99 candidates across six synthetic prompts
and four exact local model IDs. Moderate sampling improved structural diversity
in 4 of 8 baseline pairs, regressed in none, preserved paired VALID rate, and
did not increase malformed output. Baseline remains default; moderate sampling
is adopted as an optional condition. Moderate+increment is rejected as default
because two pairs regressed in VALID rate. See the
[Policy 3 Readiness Report](policy_3_readiness_report.md) for full denominators.
