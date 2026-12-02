# ADR 0071 — Pair detected features by geometry in `cadx compare`

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, first entry, proposal 3 (review item A3);
  deferred by ADR 0065

## Motivation

`compare._compare_features` pairs the features of two runs by `id`. A
feature that the inspector detects from a STEP export gets the id
`feat.auto_<label>_<kind>_<n>`, where `n` counts the features of that kind on
that part in face order (`inspector._detected_topology_features`). Adding one
hole to a plate can therefore renumber every other hole on the plate. If the
new hole's face comes first, the old `..._cylindrical_hole_1` is now `_2`,
and so on. `cadx compare` then reports each unchanged hole as changed (its
`center` moved to the next hole's center), or as removed plus added when the
count shifts past the end. An agent reading the report cannot tell that one
hole was added and nothing else changed.

## Decision

1. **Which ids are detection-numbered.** A feature record is
   detection-numbered when `detected` is `true` **and** its `id` starts with
   `feat.auto_`. Every other record has an authored id. Both conditions are
   required because each alone has a false positive:
   - `detected: true` is set only by the inspector, and ADR 0066 never copies
     it onto a confirmed publication. But `publish_feature(..., detected=True)`
     is not rejected, so an authored id could carry the flag.
   - `publish_feature("auto_plate_cylindrical_hole_1", ...)` produces an
     authored id with the `feat.auto_` prefix.
   Ids that are stable by construction, such as the sheet-metal bend
   features `feat.<label>_bend_<n>` and the ADR 0040 holes
   `feat.<label>_hole_<n>`, are published, carry no `detected` flag, and are
   therefore authored.
2. **Authored ids pair by id.** An id present in both runs pairs its two
   records when at least one of them is authored, exactly as ADR 0065 did.
3. **Detection-numbered features pair by geometry.** The remaining
   detection-numbered records are grouped by `(kind, source_object)`.
   `source_object` is `obj.<label>`, and ADR 0065 pairs objects by that id,
   so equal strings mean the same object. Within a group, a left and a right
   record are candidates when every **locating fact** present on either side
   is present on both and agrees within the compare tolerance
   (`TOLERANCE`, the `math.isclose` rule of ADR 0065), component by
   component. The locating facts are:
   - `center` (the feature's position);
   - `axis` and `normal` (a direction), compared up to sign, because the
     inspector's axis for a hole can point either way along it;
   - `diameter` and `width` (the size across the feature).
   A locating fact that is not a number (or a list of numbers of the same
   length on both sides) makes the pair not a candidate.
   Other facts (`area`, `bbox`, `depth`, `height`, `length`, `through`,
   `convex`) are not locating: a hole that became blind, or a planar face
   that lost area to a new hole, is the same feature with a changed fact.
4. **Nearest candidate, at most once, deterministic.** The distance of a
   candidate pair is the largest ratio, over all locating components, of
   `|a - b|` to the tolerance bound `max(1e-6 * max(|a|, |b|), 1e-6)`, so a
   pair is a candidate exactly when its distance is at most 1. Candidate
   pairs are taken in ascending order of `(distance, left id, right id)`,
   and a pair is accepted when neither record is paired yet. A record with
   no locating fact at all cannot be located; it is paired by id like an
   authored record, so a future detected kind without a center keeps the
   ADR 0065 behavior.
5. **What the report shows.**
   - A paired feature whose facts differ beyond the tolerance is listed under
     `changes.features.changed`, keyed by its **left** id, as now. The `id`
     field is not compared for a geometric pair, so a renumbering alone is
     not a change and does not count toward `summary.identical`.
   - A new key `changes.features.renumbered` maps each left id to its right
     id for every geometric pair whose ids differ, sorted by left id. It is
     `{}` when nothing was renumbered. It is not a count in
     `summary.counts`.
   - Unpaired records are listed in `added` (right ids) and `removed` (left
     ids), as now.
6. **Id fallback as a second pass** (revised; see the revision note). The
   pairing of detection-numbered records has two passes:
   - Pass one is the geometric pairing of points 3 and 4.
   - Pass two takes the records still unpaired on both sides and pairs
     those with the same id, kind, and `source_object` on both sides, which
     is exactly what the code before this ADR did. Such a pair is reported
     under `changed` with every differing field. As in pass one, `id` is not
     compared and `axis` is compared up to sign, because the inspector does
     not fix the sign of a cylinder axis; a hole whose detected axis flipped
     is not a change.
   - Only records unpaired after both passes are `added` or `removed`.
   A part moved by a parameter edit, or a plate whose faces moved when it
   was widened, therefore shows each moved feature once under `changed`
   with its left and right `center`. Pass two runs only on what pass one
   left, so it never reports more added or removed records than id pairing
   did. When an edit both renumbers and moves features (a hole added first
   in detection order while the others move), pass one finds nothing and
   pass two pairs each old record with the new record that took its number:
   the same mispairing id pairing always gave.
7. **Compatibility.** Every existing key keeps its name and meaning:
   `added`, `removed`, `changed`, and the counts. For runs whose features
   all have authored ids (every existing compare test), the output is
   unchanged except for the new empty `renumbered`.

## Options considered

- **Detection-numbered by `detected` alone, or by the prefix alone.**
  Rejected; each has the false positive in point 1.
- **A metric distance in millimetres with a looser threshold** (for example
  0.01 mm, or a fraction of the diameter). Would report a small move as a
  changed `center`. Rejected: it introduces a second tolerance that the
  report does not state, and a threshold that is right for a 3 mm hole is
  wrong for a 300 mm planar face. The compare tolerance is already the
  definition of "the same number" in this report.
- **Optimal assignment** (Hungarian algorithm) instead of greedy
  nearest-first. With candidates restricted to matches within the
  tolerance, two candidates for one record are coincident features; the
  greedy order and the id tie-break give a stable answer at lower cost.
- **No fallback: a feature that moved is removed plus added** (the first
  version of point 6). Rejected in revision: "what changed after I edited a
  parameter" is the main use of `cadx compare`, and a moved part or a
  widened plate then listed every detected feature twice where ADR 0065
  showed one `changed` record with the center delta.
- **Fall back to id pairing for leftover detected records** (chosen,
  point 6). It can mispair when an edit both renumbers and moves features,
  but never worse than id pairing, and it reports moves the common way.
- **Compare detected features in the part frame** (subtract the object's
  placement), so moving a part keeps its features paired geometrically.
  Deferred: it needs the placement rotation as well as the translation,
  does not help a widened plate, and the id fallback already covers a move
  that does not renumber.

## Success criteria

- Two runs of one design where the second adds a hole that sorts first in
  detection order: the unchanged holes are not in `added`, `removed`, or
  `changed`; the new hole is the one entry in `added`; `renumbered` maps
  each old id to its new id.
- The same with an added part: the existing parts' detected features pair.
- A detected hole whose `through` or `depth` changed in place is listed
  under `changed` by its left id, with no `id` field in the record.
- A part moved by 5 mm: its detected holes and faces are under `changed`
  with left and right centers, none under `added` or `removed`. A widened
  plate: holes unchanged, moved faces `changed`.
- A detected feature that moved and was renumbered is removed plus added.
- Axis compared up to sign; kind and source object must match; each record
  pairs at most once; ties resolve the same way on every run.
- An authored id pairs by id even with the `feat.auto_` prefix or the
  `detected` flag alone.
- Every existing test in `tests/test_compare_runs.py` passes unchanged.

## Failure criteria

- An existing compare key changes name or meaning.
- A renumbering alone makes `summary.identical` false.
- A feature pairs with a feature of another kind or another object.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_compare_feature_pairing.py` adds 20 tests: 19
  kernel-free on hand-written `spatial.json` files and one `kernel` test
  through the CLI. Before the change 13 of the 19 kernel-free tests failed
  (every test that expects geometric pairing or the `renumbered` key). The 6
  that passed pin branches whose result id pairing already gave: kind and
  source object must match, a locating fact on one side or malformed does
  not pair, an id authored on one side pairs by id, and a detected record
  without locating facts pairs by id.
- **Reported case, real runs.** A plate with holes at x = -20, 0, 20 and a
  second run with one more at x = -30, which is detected first. Before:
  `added` was `..._cylindrical_hole_4` (the wrong hole) and all three
  unchanged holes were in `changed` with their neighbours' centers. After:
  `added` is `..._cylindrical_hole_1` (the new hole), no hole is removed or
  changed, and `renumbered` maps holes 1, 2, 3 to 2, 3, 4. The two planar
  faces that lost area to the new hole are in `changed` with `area` only.
  The detected centers of the unchanged holes were equal within the
  tolerance across the two runs, which the tight pairing rule needs.
- **Compatibility.** The 17 tests of `tests/test_compare_runs.py` pass
  unchanged. For authored ids the only output difference is the added empty
  `renumbered`.
- **Gate.** Fast suite 531 passed, 19 skipped; `ruff check src tests` and
  `python3 -m mypy` clean.

### Revision: id fallback (point 6)

The first version reported every moved detected feature as removed plus
added. That was a regression against ADR 0065 for the common edit, a
parameter that moves a part or resizes it, and point 6 was replaced by the
two-pass rule on branch `opus/adr-0071-id-fallback`.

- **Tests.** Seven tests in `tests/test_compare_feature_pairing.py` cover
  the revision; 5 failed before it: a hole moved or resized with its id
  (now `changed`), a part moved by 5 mm (every hole and face `changed` with
  only `center`, none added or removed), a widened plate (holes unchanged,
  the three moved faces `changed`), and the mixed case. The 2 that passed
  pin limits of pass two: a moved and renumbered hole is still removed plus
  added, and the fallback needs the same kind and source object. Three
  tests of the first version had their expectation reversed by this
  revision and were rewritten: the moved hole and the resized hole (now
  `changed`), and the flipped planar normal (now given different ids, so it
  still shows that pass one keeps the normal's sign).
- **Mixed case.** Holes at x = 10, 30, 50; the edit adds a hole at x = 0
  that is detected first and moves the others by 5 mm. Pass two pairs
  hole 1 (x = 10) with the new hole 1 (x = 0), and so on, and reports
  hole 4 (x = 55) as added. The test asserts this mispairing; it is the
  result id pairing gave before this ADR.
- **Real runs.** A three-hole plate with `placement=Location((dx, 0, 0))`,
  `dx` 0 then 5: nothing added or removed, all 3 holes `changed` in
  `center` only, all 6 planar faces in `center` and `bbox`. The same plate
  widened from 80 to 90 mm (centered, so both ends move): holes not listed,
  the two end faces `changed` in `center` and `bbox`, the four side faces
  in `area` and `bbox`. The renumbering run above is unchanged.
- **Gate.** Fast suite 575 passed, 19 skipped; the `kernel` tests of the
  two compare files, `test_cli_contract.py`, and
  `test_end_to_end_agent_loop.py` 3 passed; `ruff check src tests` and
  `python3 -m mypy` clean.
