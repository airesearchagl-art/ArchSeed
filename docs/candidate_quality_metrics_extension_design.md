# Additional Candidate Quality Metrics Design

## Status

Opening distribution and exact duplicate/overlap observations are implemented
as production Candidate Metrics under opening Metric schema `1.0`. Production
uses the recorded fixed tolerance `0.000001 mm`. The remaining observations in
this document are read-only prototypes, anonymous fixtures, and offline
simulation only.

The production extension does not connect these fields to Score Policy v2,
Best Candidate selection, or Ranking. It also does not change Validator, JSON
Schema, Repair Loop, SketchUp import, or LM Studio connectivity.

The expanded production validation now covers 17 sessions and 51 candidates.
Opening Metrics were calculable for 21 candidates. One of seven comparable
sessions showed collision severity differences, while none showed
distribution differences. See
[Opening Metrics Validation Expansion Report](opening_metrics_validation_report.md).
This evidence is insufficient to connect these Metrics to Score Policy 3.0.

The goal is to identify prompt-independent deterministic observations that may
distinguish normal candidates inside one generation session before a possible
Score Policy 3.0 is implemented.

The footprint and opening-assignment foundation is now implemented under
Candidate Quality Metrics schema `2.0`, geometry schema `1.0`, and footprint
schema `1.0`. It remains disconnected from Score, Selection, and Ranking.
Offline results are recorded in the
[Policy 3 Metrics Foundation Report](policy_3_metrics_foundation_report.md).

## Design Principles

- Calculate only from explicit ArchSeed JSON and deterministic derived geometry.
- Use millimeters and the local rectangular coordinate system already used by
  Validator and SketchUp import.
- Never infer missing levels, wall assignments, building use, prompt intent, or
  repair severity.
- Keep Metric values, warnings, Score, and Ranking as separate responsibilities.
- Do not claim that a larger Metric value is better.
- Do not claim regulatory compliance or architectural quality.
- Return `NOT_CALCULATED` or `PARTIAL` with explicit reasons when inputs are
  insufficient.
- Preserve input JSON and produce deterministic JSON-serializable output.
- Require no migration of existing Candidate Session or Summary JSON.

## Current Data Inventory

| Information | Current source | Unit / coordinate | Availability |
| --- | --- | --- | --- |
| Footprint width and depth | `building.footprint` | mm | Required positive rectangle |
| Footprint area and perimeter | Derived from width/depth | mm2 / mm | Deterministic |
| Exterior wall span | north/south = width; east/west = depth | mm | Derived virtual wall |
| Wall endpoint direction | SketchUp importer | local x/y | Derived, not stored |
| Levels | `building.levels[].name/height` | name or zero-based index; mm | Required |
| Generated wall clear height | level height - slab thickness | mm | Deterministic |
| Opening type | `window` or `door` | categorical | Required per opening |
| Opening wall | north/south/east/west | categorical | Required per opening |
| Opening horizontal position | `offset_mm` from the wall's modeled start | mm | Required |
| Opening dimensions | width/height and optional sill | mm | Required/defaulted |
| Opening level | level name or zero-based index | categorical | Required |
| Independent wall ID / level | Not stored | none | Unavailable |
| Arbitrary footprint polygon | Not stored | none | Unavailable |
| Candidate processing data | Session validation/repair fields | categorical | Available outside candidate JSON |

For south/north walls, the opening offset follows local x. For west/east
walls, it follows local y. Vertical position is sill height above the generated
wall bottom. The prototype uses the same default slab thickness of 180 mm and
default window sill height of 900 mm as Validator.

The current schema represents only a rectangular footprint. Wall endpoints are
therefore derivable, but no independent wall object exists. An opening's level
also identifies the virtual wall level, so a true wall/opening level mismatch
cannot be observed independently.

## Prototype

`tools/simulate_candidate_quality_metrics.py` reads candidate JSON or Candidate
Session JSON without changing it. It does not call production Score functions
or Best Candidate selection. It emits:

- per-candidate prototype Metric values, statuses, and sorted warnings
- calculated/missing counts
- minimum, maximum, mean, median, population variance, and unique value count
- per-session unique value counts

Prototype output is design evidence, not a production Metric record or Score.
It should be written under an ignored path such as `draft_sessions/`.

```powershell
python tools/simulate_candidate_quality_metrics.py `
  draft_sessions/session-a.candidates.session.json `
  --output draft_sessions/additional-quality-metrics.json
```

## Evaluated Metrics

### Opening Distribution

Purpose: observe how openings are distributed among the four exterior wall
directions without asserting that uniform distribution is desirable.

For wall `w`:

```text
n_w = analyzed opening count on wall w
N = sum(n_w)
available_wall_length_w = wall_span_w * level_count
count_density_w = n_w / available_wall_length_w
nominal_width_coverage_w = sum(opening_width_w) / available_wall_length_w
maximum_wall_concentration = max(n_w) / N
normalized_entropy = -sum(p_w * ln(p_w)) / ln(4), p_w = n_w / N
gini = sum(|n_i - n_j|) / (2 * 4 * N)
```

- Units: counts and ratios are unitless; count density is openings/mm.
- Output range: concentration and Gini `[0, 1]`; normalized entropy `[0, 1]`.
- Tolerance: none for counts; dimensions must be finite and positive.
- Empty openings: `COMPLETE`; concentration, entropy, and Gini are `null`.
- One opening: concentration `1`, normalized entropy `0`, Gini `0.75`.
- Missing opening fields: `PARTIAL`; malformed openings are not inferred.
- Warning candidates: unanalyzable opening records and unavailable wall spans.
- False-positive risk: a concentrated distribution can be intentional.
- False-negative risk: direction-level aggregation hides spacing differences on
  the same wall.
- Score use: observation only until representative session-level variance and
  a non-normative interpretation are established.
- Complexity: `O(openings)`.

Door and window distributions may be separated in a future production Metric,
but the prototype does not infer that either type must exist.

### Exact Duplicate And Overlapping Openings

Purpose: detect repeated or intersecting opening rectangles on the same virtual
wall and level.

Each opening is represented in wall-local 2D coordinates:

```text
horizontal interval = [offset, offset + width]
vertical interval = [sill, sill + height]
```

An exact duplicate has equal level, wall, type, offset, width, height, and sill
within `0.001 mm`. An overlap exists when both horizontal and vertical
intersection are greater than `0.001 mm` in their respective dimensions.

Outputs:

- exact duplicate pair count
- overlap pair count excluding exact duplicates
- intersecting pair count including exact duplicates
- total intersection area in mm2
- maximum intersection area / smaller opening area

Only unordered pairs with `i < j` are examined, so a pair is never counted
twice and self-comparison is excluded. Different walls or levels are not
compared. Production reports exact duplicates separately; they do not
contribute to the non-duplicate overlap count, total overlap area, or maximum
overlap ratio.

- Status: `COMPLETE` when every opening is usable; otherwise `PARTIAL`.
- Missing assignment or dimensions: skip that opening and warn; do not infer.
- False-positive risk: intentionally layered indicators may intersect.
- False-negative risk: the current rectangle representation cannot detect
  non-rectangular intersections.
- Policy 3.0 use: promising gate/warning input; continuous overlap severity
  requires further distribution evidence.
- Complexity: `O(openings^2)`, bounded by the current 200-opening schema limit.

The `0.001 mm` tolerance remains a historical prototype equality tolerance,
not a construction tolerance or code requirement. Production schema `1.0`
adopts a fixed `0.000001 mm` tolerance after comparing the prototype value and
a scale-aware alternative. A scale-aware value would make equality depend on
building size; the smaller fixed value is limited to numeric serialization
noise. Production records the value and unit with every Metric result.

### Opening Position Within Wall Bounds

Purpose: observe whether each opening rectangle fits inside its derived wall
span and generated clear height.

```text
horizontal overflow =
  max(0, -offset) + max(0, offset + width - wall_span)

vertical overflow =
  max(0, -sill) + max(0, sill + height - clear_height)

clear_height = level.height - slabThickness
```

Outputs include within/out-of-bounds/unknown counts, maximum overflow in mm,
total overflow in mm, and overflow divided by summed nominal width and height.
Overflow no greater than `0.001 mm` is treated as within tolerance.

- Status: `COMPLETE` with no unknown openings; otherwise `PARTIAL`.
- Missing wall, level, dimensions, or height: unknown, never inferred.
- False-positive risk: none against the current rectangular indicator model,
  but future wall-end conventions may differ.
- False-negative risk: valid offset does not prove constructability.
- Recommended role: additional validation or warning, not a quality reward.
- Current Validator already rejects horizontal and vertical overflow, so normal
  `VALID` candidates are expected to produce zero variance.
- Complexity: `O(openings)`.

The result must not be described as a regulatory violation.

### Level Reference And Wall/Opening Level Consistency

The prototype resolves opening level names and zero-based indices using the
same explicit matching rule as Validator. It reports resolved count, unknown
count, and resolution ratio.

True wall/opening level consistency is `NOT_CALCULATED`. Current JSON has no
independent wall-level record: the opening level itself determines which
virtual level wall receives the indicator. Treating this as independent
consistency would fabricate evidence.

- Level reference resolution: additional validation/warning candidate.
- Wall/opening consistency: requires an explicit wall identity/level model and
  is not recommended for the next production PR.
- String and integer references that resolve to the same level are equivalent;
  arbitrary normalization or fuzzy matching is prohibited.

### Footprint Compactness

The prototype compares three deterministic observations:

```text
compactness = 4 * pi * area / perimeter^2
area_perimeter_squared = area / perimeter^2
bounding_box_fill_ratio = footprint_area / bounding_box_area
```

- Units: all are scale-invariant and unitless.
- Status: positive width/depth required; otherwise `NOT_CALCULATED`.
- Current rectangular schema: bounding-box fill ratio is always `1`.
- Irregular footprint: unavailable in ArchSeed v0.1 JSON and not inferred from
  unknown fields.
- False-positive risk: compact or elongated forms may both be intentional.
- Score use: not recommended now. For the current rectangle it largely
  restates aspect ratio and does not add independent candidate evidence.
- Complexity: `O(1)`.

Higher compactness is not defined as universally better.

## Other Metric Candidates

| Candidate | Current JSON | Decision |
| --- | --- | --- |
| Near-duplicate openings | Technically possible | Defer until a domain tolerance is justified |
| Opening dimension plausibility | Dimensions available | Observation only; useful ranges depend on intent/use |
| Opening-to-wall assignment | Wall direction available | Bounds/reference checks only; no wall ID |
| Zero-length wall | Positive rectangle enforced | Validator responsibility; no Score component |
| Duplicate wall segments | No wall segment array | Additional data required |
| Isolated wall | No wall graph | Additional data required |
| Footprint self-intersection | No polygon | Additional data required |
| Geometry coverage consistency | No independent generated geometry record | Additional data required |

## Fixture Simulation

Anonymous fixed fixtures in
`tests/test_simulate_candidate_quality_metrics.py` exercise normal and
abnormal cases.

| Fixture | Prototype observation |
| --- | --- |
| No openings | count `0`; distribution ratios `null`; collision/bounds counts `0` |
| One opening | concentration `1`; entropy `0`; Gini `0.75` |
| Four walls distributed | concentration `0.25`; entropy `1`; Gini `0` |
| Four openings on one wall | concentration `1`; entropy `0`; Gini `0.75` |
| Two exact duplicates | one duplicate pair; one intersecting pair |
| Partial overlap | one non-duplicate overlap; 1,200,000 mm2 intersection; ratio `0.5` |
| Different walls/levels | zero intersection pairs |
| Opening at wall limit | within bounds |
| Slight overflow | out of bounds above the 0.001 mm tolerance |
| Large overflow | larger maximum overflow than slight overflow |
| Vertical overflow | clear-height overflow detected |
| Level name and index | both resolve deterministically |
| Missing/unknown level | `PARTIAL`; unknown count recorded |
| Missing wall assignment | `PARTIAL`; no assignment inferred |
| Square vs scaled square | equal compactness |
| Elongated rectangle | lower compactness observation than square |
| Area/perimeter degenerate | footprint Metric `NOT_CALCULATED` |
| Irregular polygon-only input | `NOT_CALCULATED`; current schema not inferred |
| Malformed root/opening | no exception; explicit status/warnings |

These fixtures show abnormal/normal differentiation and deterministic missing
data handling. They do not establish ideal geometry or architectural quality.

## Saved Policy v2 Offline Simulation

Three ignored Candidate Sessions containing nine saved Policy v2 candidates
were read without modification. No candidate content or local absolute path is
copied into this document. All nine records were analyzed successfully.

| Metric | Count | Min | Max | Variance | Unique values | Unique values inside each session |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Opening count | 9 | 4 | 5 | 0.2222 | 2 | 1 / 1 / 1 |
| Maximum wall concentration | 9 | 0.25 | 0.40 | 0.0050 | 2 | 1 / 1 / 1 |
| Normalized entropy | 9 | 0.7610 | 1.0000 | 0.0110 | 3 | 1 / 1 / 1 |
| Gini coefficient | 9 | 0 | 0.35 | 0.0206 | 3 | 1 / 1 / 1 |
| Exact duplicate pairs | 9 | 0 | 0 | 0 | 1 | 1 / 1 / 1 |
| Non-duplicate overlap pairs | 9 | 0 | 0 | 0 | 1 | 1 / 1 / 1 |
| Out-of-bounds count | 9 | 0 | 0 | 0 | 1 | 1 / 1 / 1 |
| Maximum overflow | 9 | 0 | 0 | 0 | 1 | 1 / 1 / 1 |
| Compactness `4*pi*A/P^2` | 9 | 0.7694 | 0.7694 | 0 | 1 | 1 / 1 / 1 |

Footprint area/perimeter and wall-level distribution fields also varied across
prompts. Every calculated field had exactly one unique value inside each
session. Therefore:

- opening distribution distinguished prompt groups, not candidates generated
  from the same prompt
- collision, bounds, and compactness observations did not vary
- no difference was attributable to floating-point noise
- the saved dataset does not yet demonstrate session-level discrimination for
  these Metrics

This result does not reject collision or bounds checks: the saved candidates
simply contained no such anomalies.

## Production Opening Metric Reanalysis

After production schema `1.0` was connected, the same ignored three Policy v2
summaries and nine candidate JSON files were read again without modifying the
saved records. All nine opening Metric results were `COMPLETE`. No exact
duplicate or non-duplicate overlap pair was observed.

The distribution values remained consistent with the prototype evidence:

- maximum wall concentration: `0.25` or `0.40`
- normalized Shannon entropy: approximately `0.7610`, `0.9610`, or `1.0`
- Gini coefficient: `0`, `0.15`, or `0.35`

This confirms deterministic production/prototype agreement for the observed
fixtures and preserves the earlier conclusion: the saved dataset distinguishes
prompt groups but contains no collision anomaly. It does not prove that
collision Metrics discriminate candidates generally. The ignored candidate and
session JSON files remain untracked and were not rewritten.

## Classification And Priority

| Metric | Recommended classification | Priority | Reason |
| --- | --- | ---: | --- |
| Exact duplicate/overlap | Production Metric + warning | Adopted | Production schema `1.0`; not connected to Score or selection |
| Opening distribution | Production observation Metric | Adopted | Production schema `1.0`; descriptive only |
| Opening bounds overflow | Additional validation/warning | 3 | Clear semantics but mostly duplicates Validator |
| Level reference resolution | Additional validation/warning | 3 | Clear semantics but already enforced by Validator |
| Wall/opening level consistency | Additional data required | Defer | No independent wall level |
| Compactness | Prototype observation | Defer | Redundant with aspect ratio for rectangles |
| Perimeter-to-area ratio | Prototype observation | Defer | Scale-sensitive unless normalized; same rectangle evidence |
| Near-duplicate openings | Adoption deferred | Defer | No justified production tolerance yet |

No new Metric is approved as a Score input in this design. Collision severity
is the strongest future continuous-component candidate, but it needs
representative nonzero data and a reviewed tolerance. Opening distribution is
observational; uniformity or concentration must not be rewarded without
prompt/building-use context.

## Policy 3.0 Boundary

The Gate + Continuous architecture remains the recommended Policy 3.0
direction, but this work does not implement or finalize it.

- validation and required Metric availability remain gates
- duplicate/overlap and bounds observations may become warnings, gates, or
  continuous components only after production Metric validation
- opening distribution must not become a simple "more even is better" score
- repair remains processing metadata and must be evaluated in only one place
- `PARTIAL` remains explicit and is never re-normalized
- Metric and breakdown versions must be explicit in a future implementation
- existing unversioned/v2 data remains immutable

## Ranking Boundary

Best Candidate selection remains:

1. `VALID`
2. no repair
3. generation order

Quality Score and the production opening Metrics remain disconnected from
selection. Ranking stays blocked because the saved data showed no
within-session Metric variation. A future Ranking Policy must follow broader
production Metric distribution review.

## Recommended Next Phase

The production opening Metric extension is complete:

- exact duplicate and overlapping opening observations
- opening distribution observation fields
- deterministic status, warnings, schema version, and tolerance metadata
- Candidate Session/Summary persistence and Analysis CLI aggregation
- production fixtures and regression tests

Next, generate at least 30 candidates across multiple prompts and at least two
local models, including intentional collision fixtures. Revalidate the fixed
`0.000001 mm` tolerance against representative serialization and collision
data. Reconsider Policy 3.0 only if meaningful within-session variance is
demonstrated. Score, Best Candidate selection, and Ranking remain disconnected
during this validation phase.

The subsequent production differentiation family is described in the
[Candidate Differentiation Metrics Report](candidate_differentiation_metrics_report.md).
It owns normalized opening position, spacing, dimensions, vertical placement,
wall-width coverage, and collision normalization under a separate schema `1.0`.
Candidate Quality Metrics schema `2.0` and Opening Metrics schema `1.0` retain
their existing responsibilities and versions.

## Open Decisions

- whether production tolerance `0.000001 mm` remains appropriate after
  representative serialization and collision data review
- whether exact duplicates should be Validator failures or warnings
- whether overlap severity should use area, smaller-opening ratio, or both
- whether distribution should be split by door/window and level
- when a successor to opening Metric schema `1.0` is justified
- acceptance thresholds for session-level variation
- whether collision observations become gates or continuous components
- Policy 3.0 component formulas and weights
- COMPLETE/PARTIAL comparison behavior
- future Ranking Policy and tie handling
