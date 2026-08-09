# ArchSeed

ArchSeed is an experimental JSON-first pipeline for generating simple architectural seed models that can later be opened in SketchUp.

v0.1 intentionally does not process natural language. The supported flow is:

```text
architectural JSON
-> JSON validation
-> fixed SketchUp Ruby builder functions
-> simple massing/building model
```

## v0.3 Quickstart

ArchSeed v0.3 provides a fully local, deterministic workflow from preset-based
text input to SketchUp import. It does not use an LLM API or perform general
natural-language understanding.

Use `generated/` as the workspace for generated JSON drafts. Files matching
`generated/*.json` are ignored by Git and must not be committed. Move a
reviewed draft into `examples/` only when intentionally promoting it to a
maintained example.

1. Generate a JSON draft:

```powershell
python tools/generate_archseed_json.py "small office with openings" --output generated/small_office_with_openings.v0.1.json
```

2. Validate the generated JSON:

```powershell
python tools/validate_archseed.py generated/small_office_with_openings.v0.1.json
```

3. Print the SketchUp import command:

```powershell
python tools/print_sketchup_import_command.py generated/small_office_with_openings.v0.1.json
```

4. Load the importer in the SketchUp Ruby Console, then paste the command
   printed by step 3:

```ruby
load "C:/Users/shuns/.codex/project/ArchSeed/sketchup/archseed_loader.rb"
ArchSeed.import_json("C:/Users/shuns/.codex/project/ArchSeed/generated/small_office_with_openings.v0.1.json")
```

The import helper resolves the JSON path to an absolute path and prints it with
`/` separators for the Ruby Console.

The generator maps these fixed keywords to v0.1-compatible presets:

- `simple house`
- `compact house`
- `small office`
- `two story`
- `openings` as a window and door modifier

Unknown input falls back to the simple house preset and writes a warning to
stderr. Add `--validate` to generate and validate in one command:

```powershell
python tools/generate_archseed_json.py "small office with openings" --output generated/small_office_with_openings.v0.1.json --validate
```

Validation failures return a non-zero exit code. Without `--output`, generated
JSON is written to stdout and validation messages are written to stderr.

## v0.4 Draft Sessions

ArchSeed v0.4 preparation adds a local draft session format on top of the v0.3
generate, validate, and import-command workflow. It still uses fixed preset
keywords and does not use an LLM API or external API.

Create a generated ArchSeed JSON file and a session record together:

```powershell
python tools/create_draft_session.py "small office with openings" --output-session draft_sessions/small_office_with_openings.session.json --output-json generated/small_office_with_openings.v0.1.json
```

The session JSON records:

- `user_prompt`
- `generator_mode`
- `generated_archseed_json_path`
- `validation_status`
- `validation_message`
- `sketchup_import_command`
- `created_at`
- `notes`

Files matching `generated/*.json` and `draft_sessions/*.json` are local working
artifacts and are ignored by Git. Their `.gitkeep` files remain tracked.

When importing into SketchUp, do not paste a `file:///...` URL into the Ruby
Console. Paste the complete `ArchSeed.import_json("...")` line printed by
`tools/print_sketchup_import_command.py` or stored in the session JSON under
`sketchup_import_command`.

### Safe LLM Configuration Design

ArchSeed v0.4 uses LM Studio as the first local LLM server candidate. The
example configuration uses `provider: "lmstudio"`, `mode: "local"`, and the
default local endpoint `http://localhost:1234/v1`.

```powershell
python tools/validate_llm_config.py config/llm_config.example.json
```

Start Local Server in LM Studio, then check its OpenAI-compatible models
endpoint:

```powershell
python tools/check_lmstudio_server.py --config config/llm_config.example.json
```

The check performs only a local `GET /v1/models` request. It does not send a
prompt or generate content. The validator permits only `localhost` or
`127.0.0.1`, requires `allow_external_api` and `require_api_key` to remain
`false`, and limits output to ArchSeed v0.1 JSON without Markdown or executable
code.

Preview the prompt intended for a future local LM Studio request:

```powershell
python tools/preview_llm_prompt.py "small office with openings"
```

The preview validates `config/llm_config.example.json` and prints the planned
prompt to stdout. It does not contact LM Studio or perform LLM generation.

Generate an ArchSeed JSON candidate with the local LM Studio server:

```powershell
python tools/generate_with_lmstudio.py "small office with openings" --output-json generated/lmstudio_small_office_with_openings.v0.1.json --output-session draft_sessions/lmstudio_small_office_with_openings.session.json
```

The CLI reads the local `/models` list and prefers chat-oriented model names
such as `instruct`, `coder`, or `chat` while ignoring embedding models. If LM
Studio exposes multiple models, specify one explicitly when needed:

```powershell
python tools/generate_with_lmstudio.py "small office with openings" --model qwen3-coder-30b-a3b-instruct --output-json generated/lmstudio_small_office_with_openings.v0.1.json --output-session draft_sessions/lmstudio_small_office_with_openings.session.json
```

The generator sends the same output-constrained prompt to the local
`/chat/completions` endpoint, extracts the JSON object from the model response,
writes it to `generated/`, validates it with the ArchSeed validator, and records
the validation result plus the SketchUp import command in `draft_sessions/`.
Markdown fences are tolerated when extracting the JSON candidate, but the
generated result is treated only as data and is never evaluated as code.

If JSON extraction or validation fails, the CLI exits with a non-zero status and
writes an `INVALID` session record when possible. Model quality varies, so
review the generated JSON before importing it into SketchUp.

## v0.5 JSON Repair Loop

When local LM Studio generation returns a JSON object that fails ArchSeed
validation, the generator can make a limited repair attempt using the validator
error:

```powershell
python tools/generate_with_lmstudio.py "small office with openings" --output-json generated/lmstudio_small_office_with_openings.v0.1.json --output-session draft_sessions/lmstudio_small_office_with_openings.session.json --repair-attempts 1
```

The default is `--repair-attempts 0`, so repair is opt-in. Values from 0 through
3 are accepted. Repair runs only after validation fails, preserves the original
building intent and openings, and asks the local model to correct only the
reported validation error. The draft session records `repair_attempts`,
`repair_status`, `repair_messages`, and `final_validation_status`.

An existing invalid file can also be repaired directly:

```powershell
python tools/repair_archseed_json.py generated/invalid.v0.1.json "$.building.footprint.width must be > 0 and <= 200000" --output generated/repaired.v0.1.json
```

### Repair Smoke Test

Create an intentionally invalid copy of a valid sample, confirm that validation
fails, ask the local LM Studio model to repair it, and validate the result:

```powershell
python tools/create_invalid_archseed_json.py examples/small_office.v0.1.json --output generated/invalid_small_office.v0.1.json
python tools/validate_archseed.py generated/invalid_small_office.v0.1.json
python tools/repair_archseed_json.py generated/invalid_small_office.v0.1.json --validation-error "Generated test invalid JSON should be repaired to ArchSeed v0.1 schema" --output generated/repaired_small_office.v0.1.json
python tools/validate_archseed.py generated/repaired_small_office.v0.1.json
python tools/print_sketchup_import_command.py generated/repaired_small_office.v0.1.json
```

The first validation command is expected to exit with a non-zero status. The
helper defaults to an invalid footprint dimension; `--corruption` also accepts
`missing-required` and `invalid-opening-wall`. Repair quality depends on the
loaded local model and prompt response, so a failed repair requires manual JSON
review. Both smoke-test files remain under `generated/` and outside Git
management.

After the repaired JSON is `VALID`, paste the complete
`ArchSeed.import_json("...")` line printed by
`tools/print_sketchup_import_command.py` into the SketchUp Ruby Console. Do not
paste a `file:///...` URL. Repair restores compatibility with the ArchSeed JSON
validation rules; it does not guarantee architectural quality. Inspect the
generated dimensions, openings, geometry, Tags, Outliner hierarchy, and
materials in SketchUp before accepting the result.

Every repaired candidate is saved as data and validated before success is
reported. The repair loop is not guaranteed to succeed; inspect the validator
message and repair the JSON manually when all attempts fail. It uses only the
configured LM Studio server on `localhost` or `127.0.0.1`, with no API key,
provider SDK, metered cloud API, or executable-code evaluation.

The draft session workflow remains fully local and output-constrained. ArchSeed
does not use metered cloud APIs, provider SDKs, API keys, or `.env` files in this
workflow. Files matching `generated/*.json` and `draft_sessions/*.json` remain
outside Git management.

## v0.6 Multiple Candidates

ArchSeed v0.6 can ask the configured LM Studio local server for multiple JSON
candidates, validate each candidate, optionally apply the existing repair loop,
and select one best candidate:

```powershell
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3 --repair-attempts 1
```

Save the concise comparison as JSON when a review artifact is useful:

```powershell
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3 --repair-attempts 1 --summary-json draft_sessions/candidates.summary.json
```

`--count` accepts 1 through 5 and defaults to 3. Each run writes candidates to
`generated/candidates/<run_id>/candidate_XX.v0.1.json`, copies the selected JSON
to `generated/candidates/<run_id>/best_candidate.v0.1.json`, and records the
comparison in `draft_sessions/<run_id>.candidates.session.json`.

Selection is deterministic: a `VALID` candidate is required, a candidate that
is valid without repair ranks above a repaired `VALID` candidate, and ties go
to the earlier candidate. The session records each candidate's validation and
repair status, `selected_candidate`, `selection_reason`, and the SketchUp import
command for the copied best candidate.

After generation, stdout lists each candidate's index, validation status,
repair status, final validation status, selection flag, and JSON path. The
`BEST CANDIDATE` section shows `selected_candidate`, explains the ranking in
`selection_reason`, and prints the complete `ArchSeed.import_json("...")` line
to paste into the SketchUp Ruby Console. The optional summary JSON contains the
same concise comparison without duplicating detailed validation and repair
messages from the full candidate session.

Files under `generated/candidates/`, including the best candidate, and files
matching `draft_sessions/*.json`, including summary JSON files, are local
artifacts outside Git management.
The workflow uses only LM Studio on `localhost` or `127.0.0.1`; it uses no API
key, external cloud API, or metered API. Selection confirms schema validity,
not architectural quality. Review the best candidate and its imported SketchUp
model visually before accepting it.

## v0.7 Candidate Quality Metrics

ArchSeed v0.7 begins recording deterministic quality metrics for each candidate
after final validation. These metrics make valid candidates easier to compare
without asking an LLM to assign a subjective score. They are included in the
full candidate session, the stdout comparison, and optional `--summary-json`
output.

The initial metrics are:

- `footprint_area`: footprint width multiplied by depth, in square millimeters
  (`mm^2`).
- `aspect_ratio`: the longer footprint dimension divided by the shorter one;
  unitless and always at least 1 for valid dimensions.
- `wall_count`: four generated exterior wall runs per level for the current
  rectangular footprint model.
- `opening_count`, `door_count`, and `window_count`: counts from
  `building.openings`.
- `total_opening_area`: sum of `width_mm * height_mm` for all openings, in
  square millimeters (`mm^2`). This is the simple sum of each opening's nominal
  rectangular area, not the union area of overlapping openings or the area of
  actual wall cutouts.
- `opening_to_wall_area_ratio`: total opening area divided by gross generated
  exterior wall face area. Gross wall area is the sum of the exterior perimeter
  wall face area across all levels. Each level uses the generated wall height
  `level.height - slabThickness`. It is measured before subtracting openings,
  excludes interior walls, and does not include the roof parapet. The ratio is
  unitless.
- `has_door` and `has_window`: whether at least one matching opening exists.
- `repaired`: whether the candidate reached `VALID` through the existing repair
  loop.
- `validation_status`: the candidate's final validation status used when the
  metrics were calculated.

Metrics that cannot be calculated from the candidate are `null`; ArchSeed does
not infer missing dimensions. Details are recorded in
`quality_metrics_warnings`, and `quality_metrics_status` is `COMPLETE`,
`PARTIAL`, or `NOT_CALCULATED`. Non-`VALID` candidates are not force-scored.
The opening-to-wall ratio remains `null` when gross wall area is unavailable or
zero, avoiding division by zero.

These v0.7 metrics are observational only. They do not guarantee architectural
quality or compliance with building regulations. The v0.6 candidate selection
order remains unchanged: valid candidates without repair rank first, repaired
valid candidates rank next, and generation order breaks ties. A future version
may use reviewed metrics in ranking, but no metric affects selection yet.

### Opening Distribution And Collision Metrics

Each final candidate also records a versioned `opening_quality_metrics`
namespace. The production schema version is `1.0`; changing calculation
semantics or tolerance requires a version review. These metrics are stored in
Candidate Sessions and summaries, shown in the stdout summary, and grouped by
the offline Score analyzer. They are not inputs to Quality Score or candidate
selection.

Distribution observations include opening count and nominal opening width per
exterior wall, maximum wall concentration, normalized Shannon entropy, Gini
coefficient, count density in openings/mm, and nominal width coverage ratio.
North/south available length uses footprint width for every level; east/west
uses footprint depth. Nominal coverage sums opening widths and is not the union
of overlapping intervals. Empty opening arrays are `COMPLETE`; concentration,
entropy, and Gini are `null` because no distribution exists.

Collision observations compare unordered pairs once in wall-local 2D
coordinates. Only openings on the same level and wall can collide. An exact
duplicate has the same type, offset, width, height, and sill within the recorded
tolerance. Exact duplicates are reported separately and excluded from
non-duplicate overlap count and overlap area. Edge or corner contact is not an
overlap. `total_overlap_area` is square millimeters (`mm^2`);
`maximum_overlap_ratio` divides pair intersection area by the smaller nominal
opening area.

Production uses a fixed absolute equality/contact tolerance of `0.000001 mm`.
The design compared this with the prototype's `0.001 mm` tolerance and a
scale-aware tolerance. The prototype value was too large to adopt without
precision evidence, while scale-aware tolerance would change equality semantics
with building size. The smaller fixed value only absorbs ordinary numeric
serialization noise and remains deterministic across model scale. It is not a
construction tolerance. Every record includes `tolerance` and
`tolerance_unit`. Metric values are stored without presentation rounding;
consumers may round only for display and must not silently change stored values.

Missing or malformed inputs are not inferred. Distribution and collision have
separate statuses so collision can remain calculable when footprint-derived
distribution is unavailable. The namespace records `calculation_status`,
`missing_fields`, stable warning codes/messages, and `COMPLETE`, `PARTIAL`, or
`NOT_CALCULATED` component statuses. Collision and concentration observations
do not establish architectural quality, code compliance, or design intent.

## Policy 3 Shadow Quality Score

Policy 3 contract `3.0` exists only as a shadow/diagnostic score. Production
promotion is deferred because its variance-minimizing formulas encode an
unvalidated uniformity preference and can assign maximum or near-maximum
totals to duplicate/overlapping candidates. Policy v2 remains the production
default. Collision is warning-only, completeness is a gate, and repair is
outside the shadow Score.

```powershell
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3 --score-policy v3
python tools/reevaluate_policy3_scores.py "draft_sessions/**/*.candidates.session.json" --output draft_sessions/policy3-production.analysis.json
python tools/analyze_policy3_ground_truth.py "draft_sessions/**/*.candidates.session.json" --output draft_sessions/policy3-ground-truth.analysis.json --review-pack draft_sessions/policy3-ground-truth.review-pack.json
```

Explicit v3 results declare `score_policy_status: SHADOW`,
`selection_eligible: false`, and `ranking_eligible: false`. Existing JSON is not
migrated. Analysis `0.9` retains v2/v3 concentration and tie diagnostics, but
tie reduction and more unique values do not prove quality improvement. Score is
not used by the unchanged `VALID`, no-repair, generation-order selector.
Ranking is not implemented. See the
[Policy 3 Shadow Score Report](docs/policy_3_production_score_report.md) and the
[Policy 3 Quality Ground Truth Report](docs/policy_3_quality_ground_truth_report.md).

Human Quality Review schema `1.0` and Analysis `0.11` provide an offline,
score-hidden review workflow without changing the v3 formula. The blind pack hides
Score, model, generation condition, selection status, and prior labels; imported
reviews remain separate from deterministic Ground Truth. Human review is currently
unperformed (`0` reviewers and `0` reviewed candidates), so Policy v3 remains
`SHADOW`, production re-promotion is not ready, and Selection/Ranking remain
unchanged. See the
[Policy 3 Human Review Report](docs/policy_3_human_review_report.md).

Independent ground-truth contract `1.0` is fixture/offline-only and is never
required in production Candidate JSON. Analysis `0.10` compares deterministic
`ACCEPT` / `REVIEW` / `REJECT` labels with v3 while separating label provenance,
pairwise agreement, pathological inversions, and manipulation diagnostics. The
current result requires Score redesign: duplicate/overlap fixtures can remain
Validator `VALID`, become ground-truth `REJECT`, and receive v3 `100`. No human
review, production threshold, formula change, Selection connection, or Ranking
is claimed.

## v0.7 Candidate Quality Score Policy v2

Policy v2 converts deterministic candidate metrics into a prompt-independent
observation score from 0 to 100. It uses five weighted components:

- structural validity: 30 points
- metrics completeness: 20 points
- repair stability: 15 points
- opening completeness: 15 points
- geometry plausibility: 20 points

The initial geometry soft ranges are draft heuristics. Aspect ratios from 0.50
through 2.00 receive the preferred 10 points, fallback ranges receive 6,
extreme ranges receive 2, and values outside those ranges receive 0.
Opening-to-wall-area ratios from 0.05 through 0.40 receive the preferred 10
points, with corresponding fallback and extreme ranges through 0.80.

New Candidate Session and Candidate Summary records include:

- `quality_score_version: "2.0"`
- `scoring_policy_id: "archseed-static-geometry"`
- `scoring_policy_version: "2.0"`
- `breakdown_schema_version: "2"`

Each breakdown component records its points, maximum points, status, reasons,
and source metric values. `quality_score_raw` preserves the pre-clamp component
sum. Warnings remain separate from deductions. Missing values are not inferred.
`PARTIAL` scores retain each component's maximum and are not re-normalized.
Non-`VALID` candidates and candidates without usable metrics remain
`NOT_CALCULATED` with a null numeric score.

Door and window observations do not mean either opening type is universally
required. The soft ranges do not account for prompt intent, building use,
region, or regulations. Policy v2 does not establish regulatory compliance or
guarantee architectural quality. Initial weights and ranges remain subject to
fixture and real-data distribution review.

Legacy score records without version fields remain unversioned and are not
rewritten or assigned an inferred version. See
[Candidate Quality Score Policy v2](docs/candidate_score_policy_v2.md) for the
implementation policy and migration constraints.

Policy v2 remains the production observation Score but is unused by
best-candidate selection. Selection still uses final validation, no-repair
preference, and generation order. Ranking is not implemented. The historical
v2 distribution review is complete; future Ranking remains deferred until a
separately validated Score meaning and Selection-connection proposal exist.

## v0.7 Candidate Quality Score Analysis

The local score analysis CLI aggregates saved Candidate Session JSON and
Candidate Summary JSON without regenerating candidates or recalculating their
scores. It observes score concentration, status distribution, session ties,
selected-candidate relationships, breakdown points, and warnings. It uses only
Python's standard library and makes no network or LLM requests.

Analyze explicit files or a shell-expanded list:

```powershell
python tools/analyze_candidate_scores.py draft_sessions/session01.json draft_sessions/session02.json
```

Use `--input` when the shell does not expand globs, and optionally save a JSON
report. Missing output directories are created automatically.

```powershell
python tools/analyze_candidate_scores.py --input "draft_sessions/*.summary.json" --output draft_sessions/score_analysis.json
```

For reproducible local Opening Metrics validation, assign an anonymous prompt
identifier and explicit local model when generating candidates:

```powershell
python tools/generate_candidates_with_lmstudio.py "small rectangular office with one door and four windows" --count 3 --repair-attempts 1 --model "ministral-3-14b-instruct-2512" --prompt-id "p1-small-office" --summary-json draft_sessions/validation-p1.summary.json
```

Session and Summary JSON record `prompt_id`, `model_id`, candidate/repair
settings, temperature, and output-token limit. They do not record secrets.
Analysis report version `0.9` preserves prior fields and adds raw repair and
validation statuses, collision severity percentiles, calculation rates, schema
grouping, and collision/distribution differences by session. Percentiles use
linear interpolation at `(n - 1) * q` over finite sorted values. Generated
validation data remains ignored by Git.

The report includes candidate counts; score status, validation, and repair
distributions; minimum, maximum, mean, median, modes, population standard
deviation, frequencies, and 100-point concentration; session tie observations;
selected/highest agreement; breakdown point frequencies and population
variance; and warning frequencies. Integer scores use keys such as `"100"`.
Finite non-integer scores use Python's stable shortest round-trip representation,
such as `"82.5"`, so distinct stored floats are not intentionally rounded into
one bucket. Boolean, NaN, and infinite values are not treated as scores.

Policy v2 records are also grouped by `quality_score_version`. Legacy records
without that field remain `unversioned`. Mixed versions produce separate
version partitions and a warning. The combined distribution is diagnostic only
when comparison groups differ; use `analysis_by_score_version` for formal
comparison. Session tie and selected-score comparisons do not directly compare
candidates carrying different major score versions.

Full Candidate Session JSON files have a reliable session boundary and are used
for tie and selected-candidate comparisons. Candidate Summary JSON records still
contribute to overall distributions, but are excluded from session comparisons
when no reliable session identity is present. Session and summary inputs are not
automatically deduplicated; identifiable duplicate candidates are retained and
reported as possible duplicates.

One unreadable or unsupported file does not stop other inputs from being
analyzed. Exit code `0` means every input was processed, `2` means at least one
input succeeded and at least one failed, and `1` means no input was supplied or
all inputs failed. Failed-file paths are stored as workspace-relative paths or
filenames, not local absolute paths.

Analysis reports under `draft_sessions/*.json` remain excluded from Git by the
existing ignore rule. The analysis does not change Candidate Quality Score,
does not affect best-candidate selection, and cannot establish regulatory
compliance or architectural quality. Ranking remains a separate future change;
see `docs/candidate_ranking_design.md` for the decision inputs.

See
[Opening Metrics Validation Report](docs/opening_metrics_validation_report.md)
for the local multi-model production validation evidence and current
next-phase decision. The expanded evidence covers 17 sessions and 51
candidates across 3 local models and 8 anonymous prompts. Only one of seven
comparable sessions showed a Metric difference, so Policy 3.0, Score
connection, and Ranking remain deferred.

Opening Metrics schema `1.0` owns opening distribution and
duplicate/overlap observations and uses the fixed `0.000001 mm` tolerance.
Candidate Quality Metrics schema `2.0` separately owns footprint geometry,
opening geometry completeness, wall assignment coverage, and level reference
coverage. Its geometry and footprint schema versions are independently `1.0`.
All Metric schema versions are independent of Score versions, and neither
Metric family is connected to Score, Best Candidate selection, or Ranking.

The first Policy v2 real-data comparison is recorded in
[Score Policy v1/v2 Distribution Comparison](docs/score_policy_v1_v2_distribution.md).
The tested v2 dataset remained concentrated at 100 points, so Ranking remains
deferred and Quality Score remains unused by best-candidate selection.

The design-only
[Score Policy Adjustment Study](docs/candidate_score_policy_v2_1_design.md)
compares three deterministic alternatives without changing production Policy
v2. The study recommends the gate-plus-continuous architecture for further
metric development, but treats the eventual production policy as a potential
Policy 3.0 because it changes component semantics. The provisional formulas
are not implemented. Offline simulation still showed within-session ties, so
Ranking remains blocked pending broader metrics and a new distribution review.

The
[Additional Candidate Quality Metrics Design](docs/candidate_quality_metrics_extension_design.md)
records the design path for this production foundation. Items not included in
the foundation remain prototypes or future work.

## Policy 3 Metrics Foundation

ArchSeed records deterministic Policy 3 foundation observations under
Candidate Quality Metrics schema `2.0`. Footprint perimeter,
perimeter-to-area ratio, normalized compactness, logarithmic aspect deviation,
opening geometry completeness, wall assignment coverage, and level reference
coverage are stored for every candidate and included in Candidate Summary.

These Metrics are inputs to the explicit Policy 3 shadow calculation but are
not used by Best Candidate selection or Ranking. Missing values are not
inferred; calculation returns `PARTIAL` or
`NOT_CALCULATED` with deterministic warnings. Existing sessions can be copied
and enriched offline without rewriting Score:

```text
python tools/reanalyze_policy3_metrics.py draft_sessions/<session>.json --output-dir draft_sessions/policy3_reanalysis
python tools/analyze_candidate_scores.py --input "draft_sessions/policy3_reanalysis/*.json" --output draft_sessions/policy3.analysis.json
python tools/simulate_policy3_foundation.py draft_sessions/policy3_reanalysis/*.json --output draft_sessions/policy3.trials.json
```

The historical Policy 3 trial is design-only. Policy 3 remains shadow-only and
unused by Selection and Ranking.
See the [Policy 3 Metrics Foundation Report](docs/policy_3_metrics_foundation_report.md)
for formulas, units, offline results, and the current decision.

## Candidate Differentiation Metrics

ArchSeed records deterministic, prompt-independent opening observations under
Candidate Differentiation Metrics schema `1.0`. The Metric family covers
normalized wall position and edge clearance, same-level/same-wall spacing,
opening dimension dispersion, vertical placement, nominal wall-width coverage,
and normalized collision diagnostics. Length and area values use millimeters
and square millimeters; normalized ratios and coefficients of variation are
dimensionless. Geometry comparison reuses the Opening Metrics tolerance of
`0.000001 mm` without changing Opening Metrics schema `1.0`.

Each component has an independent `COMPLETE`, `PARTIAL`, or `NOT_CALCULATED`
status. Missing or invalid values remain `null`, are listed by component in
`missing_fields`, and produce deterministic warnings; ArchSeed does not infer
missing geometry. A larger spacing, clearance, dispersion, or diversity value
is an observation, not an architectural quality judgment. Collision severity
is diagnostic only and is not a Validator rule.

Candidate Session JSON stores the full Metric payload for every candidate.
Candidate Summary JSON and stdout include the principal comparison fields.
Analysis report version `0.6` adds distributions, percentiles, session/model/
prompt partitions, zero-variance diagnostics, and selected redundancy
correlations. Existing sessions can be copied and enriched without rewriting
their saved Score:

```text
python tools/reanalyze_policy3_metrics.py draft_sessions/<session>.json --output-dir draft_sessions/differentiation_reanalysis
python tools/analyze_candidate_scores.py --input "draft_sessions/differentiation_reanalysis/*.json" --output draft_sessions/differentiation.analysis.json
python tools/simulate_policy3_differentiation.py draft_sessions/differentiation_reanalysis/*.json --output draft_sessions/policy3.differentiation.trials.json
```

The three Policy 3 simulations remain historical design-only tools. Explicit
Policy 3 saves shadow Score `3.0`; Policy v2 remains the production default.
Neither Score changes the current selection order (`VALID`, no repair,
generation order), and Ranking remains absent. See the
[Candidate Differentiation Metrics Report](docs/candidate_differentiation_metrics_report.md)
for formulas, data limitations, distribution evidence, and the current Policy 3
decision.

## Candidate Generation Diversity

Multiple-candidate generation keeps its original defaults but can now run
explicit local diversity experiments with `--temperature`, `--top-p`,
`--seed-strategy`, and `--candidate-variation-strategy`. The default still uses
the config temperature, sends no seed, leaves `top_p` to the local server, and
uses the same prompt for every candidate.

```powershell
python tools/generate_candidates_with_lmstudio.py "small office with openings" --count 3 --temperature 0.7 --top-p 0.9 --seed 1000 --seed-strategy increment --candidate-variation-strategy variation-axis --summary-json draft_sessions/diversity.summary.json
```

Candidate Session and Summary JSON record generation metadata plus raw,
structural, and coarse SHA-256 fingerprints. Analysis report version `0.9`
groups fingerprint diversity by session, model, prompt, generation condition,
and paired baseline comparison. Stable `--generation-condition-id` and
`--experiment-pair-id` values make denominators and pairing explicit; resumable
local-only matrices can use `tools/run_diversity_experiment.py`. Fingerprints
are observations only: they do not affect Quality
Score, the current `VALID`/no-repair/generation-order selector, or Ranking.
Generated artifacts remain ignored by Git. See the
[Candidate Generation Diversity Report](docs/candidate_generation_diversity_report.md)
for canonicalization rules, seed formulas, experiment conditions, and limits.
The final strategy and production gates are recorded in the
[Policy 3 Readiness Report](docs/policy_3_readiness_report.md).

## v0.1 Scope

- Define a minimal `archseed.v0.1` JSON format.
- Validate JSON locally before importing it into SketchUp.
- Build a simple SketchUp model from fixed Ruby functions.
- Avoid dynamic code execution in SketchUp Ruby.

## v0.2 Editable Geometry

ArchSeed v0.1.0 generated the complete building geometry inside one group.
ArchSeed v0.2 keeps an overall building group, organizes floor and wall groups
under stable level groups, and keeps the roof as a separate group. This makes
each level and geometry category easier to find and edit in SketchUp without
changing the v0.1 schema version or import flow.

### Outliner Hierarchy

For `examples/simple_house.v0.1.json`, the generated groups are:

```text
ArchSeed Building - Simple House v0.1
|-- ArchSeed Level 1
|   |-- ArchSeed Floor - Level 1
|   |-- ArchSeed Walls - Level 1
|   `-- ArchSeed Openings - Level 1 (when defined)
|-- ArchSeed Level 2
|   |-- ArchSeed Floor - Level 2
|   `-- ArchSeed Walls - Level 2
`-- ArchSeed Roof
```

Level and element group names are derived from each validated JSON level name.

### SketchUp Tags

ArchSeed creates or reuses the following Tags and assigns them to generated
element Group instances:

- `ArchSeed Floor`
- `ArchSeed Walls`
- `ArchSeed Roof`
- `ArchSeed Openings`

Building and level wrapper Groups are explicitly kept `Untagged`. ArchSeed does
not assign category Tags to raw edges or faces; Tags are assigned only to Group
instances. This follows SketchUp modeling practice and allows category
visibility to be controlled from the Tags panel without changing the Outliner
hierarchy.

### SketchUp Materials

ArchSeed creates or reuses stable materials and applies them to generated
element Group instances:

- `ArchSeed Floor Material` - muted gray-green
- `ArchSeed Wall Material` - warm off-white
- `ArchSeed Roof Material` - blue-gray
- `ArchSeed Window Material` - semi-transparent blue
- `ArchSeed Door Material` - warm brown

The `ArchSeed Openings` wrapper keeps its category Tag without a single
material so its window and door child Groups remain visually distinct.
Materials are assigned independently from Tags and do not change the Outliner
hierarchy.

### Simple Opening Indicators

An optional `building.openings` array can place simple window and door
indicators on the north, south, east, or west wall of a level. Each opening
defines:

- `type`: `window` or `door`
- `level`: an exact level name or a zero-based level index
- `wall`: `north`, `south`, `east`, or `west`
- `offset_mm`, `width_mm`, and `height_mm`
- optional `sill_height_mm` (defaults to 900 mm for windows and 0 mm for doors)

These indicators are colored rectangular faces grouped under
`ArchSeed Openings - <level name>` and assigned the `ArchSeed Openings` Tag.
They show intended opening positions only. ArchSeed v0.2 does not cut or
boolean-subtract openings from wall geometry.

### Geometry Dimension Rules

- JSON dimensions are millimeters and are converted to SketchUp inches.
- A level `height` is the floor-to-floor distance from its slab bottom to the
  next level or roof slab bottom.
- The floor slab starts at the level base and uses `slabThickness` (default:
  180 mm).
- Walls start at the floor slab top and stop at the level top. Their clear
  generated height is therefore `level height - slab thickness`.
- Wall depth uses `wallThickness` (default: 150 mm).
- The flat roof slab starts at the final level top and uses the slab thickness.
- The parapet starts at the roof slab top and uses `parapetHeight` (default:
  300 mm).
- Floor, walls, and roof remain separate named groups inside the building group.

## Sample JSON Files

- `examples/simple_house.v0.1.json` - baseline two-level house sample
- `examples/small_office.v0.1.json` - single-level small office massing sample
- `examples/two_story_box.v0.1.json` - two-story box for level and height checks
- `examples/compact_house.v0.1.json` - single-level compact residential sample
- `examples/house_with_openings.v0.1.json` - window and door indicator sample

Import a specific sample from the SketchUp Ruby Console:

```ruby
ArchSeed.import_json("C:/Users/shuns/.codex/project/ArchSeed/examples/small_office.v0.1.json")
```

Import the opening indicator sample:

```ruby
ArchSeed.import_json("C:/Users/shuns/.codex/project/ArchSeed/examples/house_with_openings.v0.1.json")
```

## Repository Layout

```text
schemas/                     JSON Schema reference
examples/                    Minimal sample building JSON
tools/validate_archseed.py   Local JSON validator
tools/generate_with_lmstudio.py
                             Local LM Studio JSON generation helper
sketchup/archseed_loader.rb  SketchUp Ruby loader
tests/                       Python tests for validation and safety checks
```

## Quick Start

ArchSeed v0.1 includes a JSON Schema reference and a small Python validator.
The current Python validator implements the v0.1 validation rules directly.
A future version may switch to validating directly against the JSON Schema file.

Validate the sample JSON:

```powershell
python tools/validate_archseed.py examples/simple_house.v0.1.json
```

Run tests:

```powershell
python -m pytest
```

## SketchUp Usage

1. Open SketchUp.
2. Open the Ruby Console.
3. Load `sketchup/archseed_loader.rb`.
4. Run:

```ruby
ArchSeed.import_json
```

5. Select `examples/simple_house.v0.1.json`.

SketchUp stores model lengths internally in inches. ArchSeed v0.1 JSON uses millimeters and converts to inches at import time.

## Safety Policy

The SketchUp Ruby loader must not use:

- `eval`
- `instance_eval`
- `module_eval`
- `class_eval`
- `system`
- `exec`
- `spawn`
- backtick command execution
- arbitrary shell execution
- AI-generated Ruby code execution

The importer parses JSON data only and maps it to fixed geometry functions.
