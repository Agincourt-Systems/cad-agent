# ADR 0083 — `hole_to_bend` measures a countersunk hole at its surface diameter

- **Status:** accepted
- **Date:** 2026-12-02
- **Source:** LOG.md, 2026-12-01, "found during this work", item 3

## Motivation

ADR 0079 made `hole_to_edge` and `min_web` measure a countersunk hole at its
countersink's `diameter_major`, because at the surface the material ends
there, not at the bore wall. It left `hole_to_bend` on the bore diameter. Its
reason (decision 7) was scope: the brief limited ADR 0079 to two rules and
named the extension as a separate proposal. It gave no physical reason.

The physics is the same for the bend. A bend stretches the outside face and
compresses the inside face over a zone either side of the bend line; a hole
whose edge lies in that zone distorts. A countersink removes material at one
face, so on that face the hole's edge is the countersink's rim, closer to the
bend than the bore wall. A 4 mm bore countersunk to 8 mm, centred 7 mm from a
bend line, reports 5 mm of clearance where 3 mm remains at the surface; with
a 2 t limit on 2 mm sheet (4 mm) the rule passes a hole whose countersink rim
is inside the distortion zone. A countersink that distorts no longer seats
its fastener head, so the check passes a defect it exists to catch.

## Decision

1. **Radius.** `hole_to_bend` measures a `cylindrical_hole` that has a
   countersink at half the widest countersink's `diameter_major`, through the
   same `dfm._at_surface` helper as `hole_to_edge` and `min_web`. The lookup
   rules of ADR 0079 decision 2 apply unchanged: every feature of
   `spatial.json` is searched, so a `kind` filter or `exclude_detected: true`
   (the ADR 0051 scope for authored sheet holes) does not hide the cone; a
   cone that is not wider than the bore, or has no `diameter_major`, changes
   nothing. This reverses ADR 0079 decision 7 for `hole_to_bend`.

2. **Which face.** The rule does not ask which face the countersink is on.
   On the outside (tension) face the stretched rim ovalises; on the inside
   (compression) face the cone is upset and the fastener head no longer seats.
   Both are the defect, so neither case keeps the bore. The records could tell
   the faces apart (cone `axis` and bend `direction`), but only for a cone and
   a bend in one frame, which a sheet part does not give (decision 4).

3. **Violation record.** Unchanged keys: `features` is `[hole id, bend id]`,
   `observed` the clearance in mm, `limit` the limit. A violation that
   measured the hole at a countersink gains `countersinks`, the same
   `{feature, countersink, diameter}` list as the other two rules. Without a
   countersink the record is byte-identical to before.

4. **Frame.** `hole_to_bend` reads the first two components of the hole's
   `center` and the bend's 2D `line`, and ignores the check's `frame`. On a
   sheet part both are in the flat-pattern frame (ADRs 0033, 0040); this ADR
   does not change that. `diameter_major` is a size, not a position, so it is
   the same in every frame, and the cone's own `center` (in the folded frame
   when detection found it on a folded part) is never read: the cone is found
   by `countersink_of`, which the inspector redirects to the authored hole
   that absorbed its detected bore (ADR 0073).

5. **Counterbores.** ADR 0066 records the wide bore of a counterbore as its
   own `cylindrical_hole`, so `hole_to_bend` already measures it at its own
   diameter, and the stepped-hole exclusion in `min_web` (fix branch
   `opus/fix-min-web-coaxial-holes`) applies to hole pairs only, not to a hole
   and a bend. Nothing changes: a counterbore whose wide bore is inside the
   limit and whose narrow bore is outside gives one violation naming the wide
   bore; when both are inside, each step gives its own violation, as in
   `hole_to_edge`.

## Options considered

- **Keep the bore (ADR 0079 decision 7).** Rejected: its reason was scope,
  and the bore wall is not where the material ends at the surface.
- **Measure at the countersink only on the bend's tension face.** Rejected
  (decision 2): the compression face is also a defect, and the side cannot be
  decided across the flat and folded frames.
- **Measure the cone as its own feature against the bend.** Rejected for the
  reason ADR 0079 gives: one hole would be reported twice.

## Success criteria

- A countersunk hole whose countersink rim is inside the bend limit and whose
  bore edge is outside it violates `hole_to_bend`, and the violation names
  the countersink.
- The countersink is found under `kind: cylindrical_hole` and
  `exclude_detected: true`, and its own centre is never read.
- A plain hole's `hole_to_bend` violation record is byte-identical to before.
- A counterbore's wide bore inside the limit is reported, with the D2 fix in
  place.
- Every existing DFM test passes without an assertion change, except
  `tests/test_dfm_countersink.py::test_hole_to_bend_still_uses_the_bore_radius`,
  which pins the decision this ADR reverses.

## Failure criteria

- Any change to a violation record of a part without countersinks.
- A countersunk hole reported twice for one bend.

## After Action Report

Red: 10 new tests in `tests/test_dfm_hole_to_bend_countersink.py` (9
kernel-free, 1 kernel) plus the reversed ADR 0079 test. Against `dfm.py`
before the change, 7 failed: the rim-inside case, the `exclude_detected`
scope, the folded-frame cone centre, `frame: flat`, the one-per-bend case,
the kernel run (it reported 4.26 mm from the bore and passed), and the
reversed test (8.0 where 6.0 is now expected). The 4 that passed pin
behavior that must not change: the plain-hole record, the two cones that do
not widen the bore, and the counterbore.

Against the success criteria:

- Rim inside, bore outside: met. A 4 mm bore countersunk to 8 mm, 7 mm from
  the bend line, reports `observed` 3.0 (was 5.0) with
  `countersinks: [{"feature": "feat.bore", "countersink": "feat.sink", "diameter": 8.0}]`.
- Scope and frame: met for `exclude_detected: true` and for a cone whose
  centre is far off (never read). A `kind: cylindrical_hole` filter drops
  the bend features themselves, so `hole_to_bend` has nothing to measure
  under it; that case is not testable for this rule.
- Plain hole: met. Its whole violation record is compared and unchanged.
- Counterbore: met. The wide bore alone violates (3.0 mm), and in the same
  check `min_web` reports nothing for the two steps.
- Kernel seam: met. The sheet-metal API has no countersink, so the test
  bends a bracket with an authored 4 mm hole and cuts a 6 mm countersink on
  the folded solid with build123d. Detection's cone names the authored hole
  (`feat.bracket_hole_0`, through the ADR 0073 redirect), and `cadx
  evaluate` fails `hole_to_bend` with 3.26 mm against the 4 mm default limit
  (2 x 2 mm sheet), naming the cone.
- Existing tests: one assertion changed,
  `tests/test_dfm_countersink.py::test_hole_to_bend_still_uses_the_bore_radius`,
  renamed `test_hole_to_bend_uses_the_surface_radius`. The DFM,
  manufacturability, sheet-DFM-frame, sheet-blank, conical-feature,
  detected-dedup, and vector-validation files pass (kernel tests included),
  as do the fast suite, ruff, and mypy.

Failure criteria: none triggered. A countersunk hole near two bends gives
one violation per bend.
