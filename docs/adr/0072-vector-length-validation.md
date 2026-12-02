# ADR 0072 — Validate 3-vectors at input boundaries

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, second entry, proposal 2 (review item B2)

## Motivation

ADR 0068 made every `zip` explicit; 28 of them keep the truncating
`strict=False`. Where a `zip` combines two vectors that came from a user
(a design's placement, a published feature, a requirements file, or a
`spatial.json` read from disk), a vector of the wrong length gives a wrong
number instead of an error:

- `evaluate._axis_alignment` with a 2-component `center` measures the offset
  in the plane of the first two axes only.
- `compare._vector_delta` with a 2-component `bbox.min` reports a 2-component
  delta, and `identical` can be true for runs that differ in z.
- `dfm._pair_gap` with a 2-component center measures the web in 2D.
- `placement.placement_position` accepts `{"position": [5, 0]}`, and
  `normalize._translate_bbox` then shifts a bounding box by two components
  and drops the third. A bare 2-sequence placement is silently ignored, so
  the part is recorded at the origin.

Booleans, strings, NaN, and infinity pass through `float()` at the same
sites (`float(True)` is 1.0, `float("nan")` is NaN) and give a number that
is wrong or not comparable.

## Decision

1. **One validator.** `cadx.shared.require_vector3(value, name)` returns
   `[x, y, z]` as floats or raises `ValueError` naming the field and the
   value received. It accepts a build123d-style vector (an object with `X`,
   `Y`, `Z`) or any iterable other than a string, bytes, or mapping (a
   list, tuple, or numpy array). It rejects any other value, a length other
   than 3, a component that is a `bool` or not a real number
   (`numbers.Real`, which includes numpy scalars and excludes strings and
   `None`), and NaN or infinity. It wraps `vector_from`, which keeps its
   contract as the converter for kernel values already known to be
   3-vectors, so the inspector's kernel paths do not change.
2. **Sites validated** (input boundaries, each `zip` then made
   `strict=True`):
   - `evaluate._axis_alignment`: each feature's `center` and `axis`.
   - `compare._vector_delta`: both sides of each vector metric, named by
     object id, metric, and run side; `compare._metric` validates
     `bbox.min` and `bbox.max` before computing `bbox.center`.
   - `dfm._pair_gap`: both feature centers. An absent center still skips
     the pair, as before.
   - `placement.placement_position(placement, name)`: a `Location`'s
     position, a mapping's `position`, and a list or tuple of **any** length
     (a 2-sequence was ignored before; now it raises).
     `placement_record` also validates a mapping's `orientation`.
     `_location_from` and the synthetic mate arithmetic pass names that say
     which part's anchor, target, or parent placement it is.
   - `normalize._normalize_bbox` and `normalize._translate_bbox`: a
     synthetic publication's `bbox.min` and `bbox.max`, named by label.
3. **What the user sees.**
   - Inside a check: the `ValueError` reaches the per-check boundary in
     `evaluate._evaluate_check`, and the check record is `status: "fail"`
     with `error` "could not evaluate check (ValueError): feature 'feat.x'
     axis must be ...". The other checks still evaluate.
   - In `cadx compare`: the existing ADR 0065 `ValueError` path, which is
     `{"status": "error", "message": ...}` with **exit 2** (not 1). Not
     changed.
   - A part's own placement or synthetic bounding box: `normalize_published`
     raises inside the worker, so the run fails the way any design error
     does today: `status: "error"`, exit 1, and an entry in
     `diagnostics.json` `errors` whose message names the object label and
     the field.
   - A mate frame (anchor, target, or the parent's placement as a mate
     frame): `resolve_mates` already turns every mate exception into a
     `mate_failed` warning that names the label and leaves the part
     unplaced (ADR 0024). The `ValueError` takes that path; the run does not
     fail. Changing ADR 0024's degrade-to-warning rule is out of scope.
4. **Two components are an error.** No test, README example, or document
   passes a 2-component placement, center, axis, or bounding box (searched
   `tests/`, `README.md`, `docs/`), so no site keeps a 2D form.
5. **The other `strict=False` sites.** Classified in the table below. Sites
   in files this change does not own are not edited.

| Site | Class | Action |
|---|---|---|
| `compare.py` `_vector_delta` | input boundary | validated, `strict=True` |
| `compare.py` `_metric` (`bbox.center`) | input boundary | validated, `strict=True` |
| `dfm.py` `_pair_gap` | input boundary | validated, `strict=True` |
| `normalize.py` `_normalize_bbox` (size) | input boundary (synthetic bbox) | validated, `strict=True` |
| `normalize.py` `_translate_bbox` min, max | input boundary | validated, `strict=True` |
| `normalize.py` `_translate_bbox` size | equal by construction (validated min, max) | `strict=True` |
| `placement.py` `_mate_placement` | equal by construction (validated positions, 3-list offset) | `strict=True` |
| `placement.py` `_mate_frame_export` origin, origin_in_parent, joint_world_zero | equal by construction | `strict=True` |
| `evaluate.py` `_axis_alignment` (3 sites) | input boundary | validated, `strict=True` |
| `evaluate.py` `_resolve_point` (`obj.<label>.center`) | input boundary (spatial bbox) | not owned; should validate |
| `evaluate.py` `_point_in_cone` | equal by construction (`range(3)` vector, axis checked to length 3) | not owned; can be `strict=True` |
| `inspector.py` `_with_bbox_size` | equal by construction for runs written after this ADR (normalize validates); older `diagnostics.json` is an input boundary | not owned; leave |
| `inspector.py` `_center_from_bbox`, `_dot`, `_is_convex`, `_material_test`, `_end_is_open` (2), `_axes_parallel`, `_same_axis_line` (2) | equal by construction (kernel 3-vectors from `vector_from` and `_bbox_dict`) | not owned; can be `strict=True` |
| `inspector.py` `_center_distance` (2) | equal by construction (`_coerce_point` requires length 3) | not owned; can be `strict=True` |

No site is an intentional truncation.

## Options considered

- **Make `vector_from` strict for every caller.** Rejected: the inspector
  calls it on kernel values, and rejecting a NaN there would turn a
  successful build into a failed run, a change no review item asked for.
- **Pad a 2-component vector with zero.** Rejected by the brief and by the
  hazard: a missing z is not known to be zero.
- **Fail the run on a bad mate frame.** Rejected for this ADR: ADR 0024
  decided that every mate failure degrades to a warning, and the warning
  already names the part and now the field.
- **Validate in `registry.publish`, at the design line.** Would give a
  traceback into the design. Not done here: `registry.py` is not in this
  change's file set, and the worker error path already names the object.

## Success criteria

- `require_vector3` returns three floats for a list, tuple, numpy array,
  and build123d-style vector, and raises `ValueError` naming the field and
  the value for a wrong length, a non-iterable, a string, a bool, a
  non-numeric component, NaN, and infinity.
- A `feature_alignment` check on a feature with a bad `axis` fails with an
  `error` that names the feature and `axis`; the other checks evaluate.
- A `manufacturability` `min_web` check with a 2-component center fails
  with an `error` naming the feature and `center`.
- `cadx compare` on a `spatial.json` with a 2-component vector metric exits
  2 with a JSON error naming the object and metric, and no traceback.
- `cadx run` of a synthetic design with a 2-component placement (mapping
  and bare sequence) or bounding box fails with exit 1 and a diagnostics
  error naming the label and field; a 2-component mate frame gives a
  `mate_failed` warning naming the label and field.
- Every 3-component input gives the same result as before: the placement,
  normalize, DFM, `feature_alignment`, and compare test files pass
  unchanged.

## Failure criteria

- A valid 3-component input changes its result.
- A wrong-length vector at a listed site still gives a number.
- An error that does not name the field.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_vector_validation.py` adds 39 kernel-free tests.
  Run against the old sites (with a stand-in `require_vector3` that only
  converted), 31 failed: every rejection case of the validator, the three
  `feature_alignment` cases, `min_web`, the three compare cases, the four
  `placement_position` rejections, the mapping orientation, the five run
  failures, and the two mate warnings. The 8 that passed pin valid input:
  the accepted forms (list, tuple, vector, iterable, numpy), a valid
  `min_web` web of 1 mm, a valid synthetic placement, and
  `placement_position` on every valid form.
- **What the user sees.** Confirmed by test: a check records
  `could not evaluate check (ValueError): feature 'feat.b' axis must be 3
  finite numbers ...` and the other checks pass; `cadx compare` exits 2
  with the JSON error and empty stderr; a bad own placement or synthetic
  bbox gives run status `error`, exit 1, and a `ValueError` naming the part
  and field in `diagnostics.json`; a bad mate frame gives one `mate_failed`
  warning naming the part and field.
- **Valid input unchanged.** Validated values are used as given where the
  old code used them as given (compare deltas, synthetic bbox corners), and
  converted to floats where the old code converted (placement, alignment),
  so outputs stay identical. Kernel tests of the placement, mate, normalize,
  DFM, alignment, compare, render, and view-cone files: 127 passed. Fast
  suite: 570 passed, 19 skipped. `ruff check src tests` and
  `python3 -m mypy` clean.
- **Remaining `strict=False`.** 14 of 28 sites, all in `evaluate.py`
  (outside `_axis_alignment`) and `inspector.py`, as classified above.
- **Behavior change for odd input.** A string coordinate such as `"1.5"`
  was accepted by `float()` before and is now an error; so is a `Decimal`
  (not a `numbers.Real`). No test or document used either.
