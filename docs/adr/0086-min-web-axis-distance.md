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

## Addendum 1 (2026-12-03) — a through hole without a length spans a known thickness

**Source:** LOG.md, 2026-12-03, "Findings 1 to 4 fixed", proposal 2.

**Motivation.** Decision 4 keeps the center distance for any pair in which a
hole has no axial span. A detected hole always has one. A hole that only a
publication describes has none unless its author wrote `length` or `depth`:
every hole of a dict-geometry design, a `publish_feature` hole that detection
did not confirm, and a record from an older cadx. Such a hole next to a hole
whose center is at another height (a counterbore's wide bore, or a
publication centered on the other face) still reports a web that is too
large. For a through hole the span is often known from another fact: the
material thickness the check states, or the sheet thickness that
`publish_sheet_metal` records on the object (ADR 0050).

**Decision.**

1. A `cylindrical_hole` with `through: true` and no `length` that is a
   positive finite number takes the material thickness as its span, when the
   thickness is known from the check's `thickness` or, failing that, from the
   owning object's `sheet` metadata. The reach rules of decision 3 then
   apply unchanged: half the span for a detected hole, the whole span for a
   publication.
2. The bounding-box fallback of `dfm._resolve_thickness` is not a source.
   It is the part's smallest dimension, which for a channel made without the
   sheet-metal API is its width; a span that long would put the holes of two
   walls in one wall (the rejected option above).
3. A recorded `length` always wins. A hole that is not through, has no
   `axis`, or is on an object with neither source is measured as before.

**Success criteria.** A published through hole with an `axis` and no
`length`, beside a counterbore's wide bore, reports the web between the axis
lines when the check states `thickness` or the object carries sheet metadata.
Two published through holes centered on opposite faces of one wall do the
same. With neither source, or for a hole that is not through or has no axis,
the reported number is the one before this addendum. Published holes in two
walls further apart than twice the thickness are not paired.

**Failure criteria.** A change in any pair in which both holes record a span.
A hole whose span comes from the bounding box.

**Known limit.** Two walls closer together than the material is thick are
taken as one wall for published holes without a `length`.

**After Action Report.** All criteria are met. `tests/test_dfm_min_web_thickness_span.py`
adds 22 tests, one of them with the kernel; 7 failed before the change. The
15 that passed pin what must not change: the bounding-box thickness is not a
span, holes that are not through or have no usable axis, seven unusable
sheet thicknesses, published holes in two walls, a recorded `length` over a
stated thickness of 40 mm, and a real bracket. No existing assertion
changed (157 DFM, sheet-frame, and dedup tests pass).

The real bracket corrected the proposal this addendum came from. It named a
sheet-metal hole authored in the flat frame as the example. On a real
bracket whose flat and folded frames agree on the base flange
(`center_width=True`), detection confirms the authored holes, they gain
`length`, and the web to a counterbore was already 4.0 mm after the main
decision. Where the two frames differ (the default, and every flange past a
bend) an authored hole and a detected bore are compared across frames, and
no span makes that number meaningful; `exclude_detected: true` remains the
way to scope such a check (ADR 0051). What this addendum changes in practice
is dict-geometry designs and publications that detection did not confirm.
