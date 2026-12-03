# ADR 0086 — `min_web` measures between hole axes, within one wall

- **Status:** accepted
- **Date:** 2026-12-03
- **Source:** LOG.md, 2026-12-02, "The 16 follow-up findings implemented
  (ADRs 0083–0085)", finding 1

## Motivation

The manufacturability rule `min_web` (ADR 0018) reports the web, the material
left between two holes on one object. `dfm._pair_gap` computes it as the 3D
distance between the two feature centers minus the two radii. A detected
hole's `center` is the middle of its own cylinder along the axis, so the
center distance mixes the distance between the axes with an offset along
them. Two ordinary parts get a wrong answer.

1. **A hole through two walls.** A clevis or a U channel with a cross hole
   has two equal `cylindrical_hole` features on one axis line, one in each
   wall. The rule pairs them and reports `separation - diameter` as a web. A
   4 mm cross hole through two 3 mm walls 6 mm apart reports a 5 mm web and
   fails a 6 mm limit, although no material lies between the two holes: the
   same drill made both. The stepped-hole exclusion (LOG 2026-12-02, D2)
   skips coaxial holes only when their diameters differ.
2. **A counterbore next to a hole.** In a 10 mm plate, an 8 mm counterbore
   3 mm deep has its center 3.5 mm above the center of a neighbouring 4 mm
   through hole 10 mm away. The rule reports `sqrt(10² + 3.5²) - 4 - 2 =
   4.59 mm`; the web is `10 - 4 - 2 = 4 mm`. A 4.5 mm limit passes a web that
   violates it. The error is always toward a web that is too large.

Measuring between the axis lines fixes both, but only for holes that share a
wall. Two holes in the two flanges of a channel, 3 mm apart in the flange
plane and 40 mm apart along their axes, have axis lines 3 mm apart and no web
between them. The records cannot tell this case from holes in one wall: a
blind hole has `depth`, the length of its cylinder, and a through hole has no
length at all.

## Decision

1. **A through hole records its length.** `inspector` adds `length` (mm) to
   every detected `cylindrical_hole` with `through: true`: the axial extent
   of its cylindrical face, the value a hole that is not through records as
   `depth`. For a hole through one wall it is that wall's thickness. `depth`
   keeps its meaning (present only when the hole is not through), so
   `"depth" in feature` still means "not through". A publication confirmed by
   the detection gains `length` like any other detected fact (ADR 0066).
2. **Holes on one axis line have no web.** Two `cylindrical_hole` features on
   one object with parallel axes (either sense, the inspector's test) and
   axis lines within 0.05 mm are never reported, whatever their diameters.
   They are steps of one hole or one drilling through several walls. This
   replaces the D2 exclusion, which required different diameters.
3. **Holes in one wall are measured between their axis lines.** For two
   `cylindrical_hole` features with parallel axes that both record an axial
   span (`length` when through, `depth` otherwise, a positive number), the
   spans are the intervals `center ± span / 2` along the axis. A publication
   that detection confirmed keeps its own `center`, which an author may put
   on either face of the wall instead of at mid-depth (ADR 0012), so for a
   feature without `detected: true` the interval is `center ± span`, which
   contains the true interval in every case.
   - When the intervals overlap by more than 1e-6 mm, the web is the
     perpendicular distance between the axis lines minus the two radii.
   - Otherwise the holes are in different walls, or are steps at different
     heights of neighbouring stepped holes, and the pair is not reported. In
     the second case the web is measured by the pair of steps that do share a
     height.
4. **Everything else is measured as before.** A pair in which either hole
   lacks a usable `axis` or a span (an authored hole that detection did not
   confirm, a record from an older cadx), a pair whose axes are not parallel,
   and any pair with a slot keep the 3D center distance. A slot's `axis` is
   its length direction, not a through axis, so the rule cannot apply to it.
5. **Countersinks.** A hole is still measured at its widest countersink's
   `diameter_major` (ADR 0079); only the distance changes.
6. **Validation.** The rule now reads the `axis` of every hole it pairs, not
   only of a pair whose gap is already too small. A present `axis` that is
   not three finite numbers fails the check with the ADR 0072 error on every
   such check.

## Options considered

- **Skip equal coaxial holes and keep the center distance.** Fixes case 1
  only; case 2 still passes a violating web.
- **Measure every parallel pair between axis lines, with no wall test.**
  Needs no new field, and reports a false web between nearly aligned holes in
  the two walls of a channel, which pass today. Rejected: it trades one wrong
  answer for another on the same kind of part.
- **Infer the wall from the material thickness.** `_resolve_thickness` falls
  back to the smallest bounding-box dimension, which for a channel made
  without the sheet-metal API is its width or height, not its wall. Rejected.
- **Record `depth` on through holes.** One key for both, but `depth` on a
  through hole would break every reader that takes its presence to mean
  "not through". Rejected in favour of a separate `length`.

## Success criteria

- Equal coaxial bores in two walls of one object give no `min_web`
  violation, on synthetic records and on a real U channel.
- A hole next to a counterbore reports the web between the axis lines (4 mm
  in the example above) on a real plate.
- Two holes in different walls with parallel, displaced axes give no
  violation when both record a span.
- A pair without spans or without parallel axes reports the same number as
  before.
- A detected through hole records `length` equal to its wall's thickness; a
  hole that is not through records no `length`.
- `min_web` on 2,000 holes takes no more than 1.5 times its time before the
  change.

## Failure criteria

- A pair of holes in one wall whose web was reported before and is no longer
  reported.
- A change in any `hole_to_edge`, `hole_to_bend`, or `min_hole_diameter`
  result.
- A detected feature other than a through `cylindrical_hole` gains or loses
  a key.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_dfm_min_web_axis_distance.py` adds 25 tests, 22
  without the kernel and 3 with it. Against the code before the change 10
  failed. The 15 that passed pin behavior that must not change: the ten
  pairs without a span or parallel axes, the hole and slot pair, holes
  0.06 mm off one axis line, displaced holes in two walls (the case the
  rejected "no wall test" option gets wrong), the touching steps of
  neighbouring counterbores, and the keys of a blind hole and a boss.
- **Existing tests.** One assertion changed, as decision 2 requires:
  `tests/test_dfm_stepped_holes.py` expected a 4 mm web between equal coaxial
  bores and now expects none. The other 188 DFM, vector-validation, and
  list-entry tests pass unchanged, including every `hole_to_edge`,
  `hole_to_bend`, and `min_hole_diameter` case.
- **Real parts.** A 30 mm channel with 3 mm walls and a 6 mm cross hole
  detects two holes with `length` 3.0 and gives no `min_web` violation at a
  25 mm limit (before: a 21 mm web, a failure). A 10 mm plate with an 8 mm
  counterbore 3 mm deep and a 4 mm hole 10 mm away reports a 4.0 mm web at a
  4.5 mm limit (before: 4.59 mm, a pass). Its through holes record `length`
  7.0 and 10.0; the wide bore keeps `depth` 3.0 and gains no `length`.
- **Detected keys.** The 117 kernel tests of cylinder classification, bore
  ends, shaped hole bottoms, conical features, slots, and the detected-fact
  merge pass unchanged, so no other detected feature gained or lost a key.
- **Cost.** `min_web` on a grid of holes on one object, best of three:
  0.52 s at 484 holes (1.19 s before) and 9.1 s at 2,025 (19.3 s before).
  Each feature's center, axis, radius, and reach are now computed once
  instead of once per pair. The rule is still quadratic in the holes of one
  object; that is recorded as a proposal in `LOG.md`.
- **Left open.** A pair in which either hole has no span keeps the center
  distance, so an authored hole that detection did not confirm (a
  sheet-metal hole authored in the flat frame, for example) next to a
  counterbore still reports a web that is too large.
