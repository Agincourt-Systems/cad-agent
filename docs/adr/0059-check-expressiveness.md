# ADR 0059 — Check expressiveness: interference method, feature ranges, scoped bends

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 code review, proposals 10, 11, and 12

## Motivation

Three check types say less than an agent needs, or accept less than their
neighbours.

1. `interference` uses exact BREP intersection volume only when every selected
   object has a STEP export. If any one lacks it (a synthetic publication, a
   failed export), every pair silently falls back to bounding-box (AABB)
   overlap. The record does not say which method ran, so an agent cannot tell
   a measured "no overlap" from a box approximation.
2. `feature_count` accepts only `equals`, and `feature_dimension` accepts only
   `equals`. `dimension` accepts `equals`, `min`, and `max`. "At least four
   mounting holes" or "every slot at most 6.2 mm wide" cannot be stated. The
   two checks also select features differently: `feature_count` takes a
   top-level `kind`; `feature_dimension` takes `selector: {kind}`; neither can
   scope to one part, although `feature_alignment` selectors can
   (`source_object`).
3. `bend` reads the run's `bends.json`, which aggregates every sheet-metal part.
   `count: 2` on a run with two bent parts counts the bends of both, and an
   `angle` clause passes if any part has that angle.

## Decision

1. **Interference method.** The `interference` record gains `method`:
   `"exact"` when every selected object has a STEP export, else `"aabb"`. The
   choice stays all-or-nothing per check, as today, so methods never differ
   between pairs and pass/fail semantics do not change. An `"aabb"` record also
   carries `fallback_reason` (a sentence) and `objects_without_step` (the
   labels with no STEP export, in selection order). The reasons are: some
   objects have no STEP export; `diagnostics.json` cannot be read (every object
   is then listed); fewer than two objects are selected (no pair is measured,
   `objects_without_step` lists only objects without a STEP).
2. **Feature ranges.** `feature_count` and `feature_dimension` accept `equals`,
   `min`, `max`, and `tolerance` with the semantics of `dimension`, through the
   shared helpers `_missing_expectation_error`, `_numeric_status`, and
   `_numeric_expectation`. For `feature_dimension` every selected feature's
   value must satisfy the clauses, and an empty selection still fails (as
   today). A check with none of `equals`/`min`/`max` fails with the same error
   as `dimension` (the 2026-11-24 rule). `expected` keeps its current shape: the
   scalar `equals` when given, else `{min?, max?}`.
3. **Feature selectors.** Both checks accept `selector`, a mapping with the
   grammar `feature_alignment` already uses (`_resolve_features`): `id` (exact
   feature id), or any of `kind` and `source_object` (`obj.<label>`). Both also
   accept a top-level `kind` as shorthand for `selector.kind`, which keeps every
   existing `feature_count` file valid. Giving a top-level `kind` and
   `selector.kind` together fails the check with an `error`. No selector selects
   every feature (today's `feature_dimension` behavior). A selector that matches
   nothing is a count of 0 for `feature_count`, not an error.
4. **Bend scope.** `bend` accepts an optional `object: obj.<label>`, the key and
   form the `manufacturability` check already uses to scope to one part. With
   it, every clause (`count`, `angle`, `inside_radius`, `direction`) judges only
   the `bends.json` rows whose `label` is that part, and the record repeats
   `object`. A reference without `obj.` or a label that is not an object in the
   run's `spatial.json` fails the check with an `error` naming it. A known part
   with no bends is an observation (count 0), not an error. Without `object`
   the behavior is unchanged.

## Options considered

- **Per-pair interference methods** (exact where both objects have a STEP,
  AABB otherwise). Rejected for this ADR: it changes pass/fail for mixed runs,
  which the brief excludes. The record shape (`method` per check) would need a
  per-pair field if this is adopted later.
- **Top-level `object` for feature checks** (the `manufacturability` form)
  instead of `selector.source_object`. Rejected: `feature_dimension` already
  has `selector`, and `feature_alignment` uses the same selector grammar, so
  extending that grammar adds no new concept. `manufacturability` keeps its own
  top-level filters; harmonizing it is out of scope.
- **Bend scope key `part` or `target`.** Rejected: `target` means a value path
  in `dimension`, and `part` would be a third spelling of what
  `manufacturability` already calls `object`.
- **Unknown bend label as count 0.** Rejected: a typo would make `count: 0`
  pass.

## Success and failure criteria

Success:

- An interference record says `method: "exact"` on a STEP-backed run and
  `method: "aabb"` with the reason and the objects without a STEP otherwise; the
  existing interference tests keep their verdicts.
- `feature_count` and `feature_dimension` pass and fail correctly with `min`,
  `max`, and `equals`, and fail with the shared error when no expectation is
  given; `selector.source_object` scopes both to one part.
- A `bend` check with `object` counts only that part's bends; an unknown label
  fails with an `error`; a bend check without `object` behaves as before.
- No existing requirement file in the tests needs a change, except a test whose
  "malformed" example becomes valid by this ADR.

Failure: any existing interference, feature, or bend test changes verdict for
a reason other than a case this ADR makes valid.

## After Action Report

All success criteria are met. `tests/test_check_expressiveness.py` adds 35
kernel-free tests (one stubs `build123d.import_step`); 32 failed before the
change and 3 passed, the 3 pinning unchanged behavior (`feature_count` with
`equals`, `feature_dimension` with `equals`, an unscoped `bend`).

- `interference` records `method`, and an `aabb` record names its reason and
  the objects without a STEP export. Verdicts are unchanged: the interference
  tests in `test_evaluator_robustness.py`, `test_assembly_robustness.py`,
  `test_assembly_placement.py`, and `test_kinematic_joints.py` pass unchanged.
- `feature_count` and `feature_dimension` share `_feature_selector` and
  `_select_features`; `_resolve_features` (alignment) now uses the same filter.
- `bend` takes `object: obj.<label>`; `_check_bend` gained an optional
  `spatial` argument so the direct call in `test_sheet_metal_bend.py` still
  works.

One existing test input changed because this ADR makes it valid:
`test_evaluator_robustness.py::test_malformed_check_fails_alone[feature_count-no-equals]`
used `min: 1` as its "no expectation" example. It now uses `minimum: 1`; the
assertions are unchanged.

A behavior change beyond the brief's list: a `feature_count` without `kind` or
`selector` used to fail with `missing key 'kind'`; it now counts every feature,
matching `feature_dimension` (decision 3).
