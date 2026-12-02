# ADR 0079 — DFM edge and web rules measure a countersunk hole at its surface diameter

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, proposal C10 ("found during this work",
  item 10)

## Motivation

Since ADR 0073 a countersunk hole reaches `spatial.json` as two features: the
`cylindrical_hole` bore, with `diameter`, and a `conical_hole` with
`diameter_major`, `diameter_minor`, `included_angle_deg`, `depth`, and
`countersink_of` naming the bore's id. The DFM rules `hole_to_edge` and
`min_web` (ADR 0018) measure a hole by its `diameter`, so they measure a
countersunk hole from the bore wall. At the surface the material ends at the
countersink's larger diameter. A 4 mm bore countersunk to 8 mm, centred 5 mm
from an edge, reports 3 mm of edge distance where 1 mm of material remains at
the surface. That is the thin edge the rule exists to catch: it tears or
distorts when the part is cut or loaded, and a check that passes it is wrong.

## Decision

1. **Radius.** For `hole_to_edge` and `min_web`, the radius of a
   `cylindrical_hole` that has a countersink is half the countersink's
   `diameter_major`: the largest radius the hole reaches at a surface. The
   rules measure a copy of the bore record with `diameter` replaced, so every
   frame and code path they already have (the object bounding box, the ADR
   0044 flat frame, the pair gap) uses the larger radius with no other change.
   `diameter_major` is a size, not a position, so it is the same in the folded
   and the flat frame.

2. **Finding the countersink.** A countersink is a `conical_hole` whose
   `countersink_of` equals the bore's `id`. The lookup scans every feature of
   `spatial.json`, not only the features the check selects. The cone is part
   of the hole's geometry, not a separate thing being judged, so the check's
   `kind: cylindrical_hole` filter and `exclude_detected: true` (which drops
   every detected cone, ADR 0051) must not make the hole look smaller than it
   is. When several cones name one bore (a hole countersunk or chamfered at
   both ends), the widest one is used. A cone with no `diameter_major`, or one
   that is not wider than the bore, does not change the radius. A
   `countersink_of` that names no `cylindrical_hole` changes nothing, because
   only bores are looked up.

3. **Counterbores are already right.** ADR 0066 records a counterbore as two
   coaxial `cylindrical_hole` features: the narrow through bore and the wide
   blind bore, each with its own `diameter`. `hole_to_edge` and `min_web`
   already measure the wide bore at its own (surface) diameter, so this ADR
   changes nothing for them. (The rules also pair the narrow bore with its own
   counterbore in `min_web`; that existing behavior is out of scope and is
   listed as a proposal.)

4. **A cone without a bore is not a hole for these rules.** A `conical_hole`
   with no `countersink_of` (a drill-point cone at the bottom of a blind bore,
   a chamfer-only dimple) stays outside the hole rules, as ADR 0073 left it.
   The most common such cone, a drill point, is no wider than the bore that is
   already measured. Making bore-less cones holes would add violations to
   parts this ADR is not about.

5. **No double report.** The `conical_hole` itself is never measured by
   `hole_to_edge` or `min_web` (it is not in the rules' kinds and has no
   `diameter`); it only widens its bore. A countersunk hole therefore gives at
   most one `hole_to_edge` violation and enters each `min_web` pair once, as
   its bore.

6. **Violation record.** Existing keys keep their meaning: `features` names
   the judged features (the bore, not the cone), `observed` is the clearance
   or gap in mm, `limit` the limit. A violation that measured any feature at a
   countersink gains `countersinks`: one entry per such feature,
   `{"feature": <bore id>, "countersink": <cone id>, "diameter": <diameter_major, mm>}`.
   The key is absent otherwise, so a violation with no countersunk hole is
   byte-identical to before.

7. **Other rules.** `min_hole_diameter` keeps judging the bore's `diameter`:
   the drill size is what a shop's minimum hole limit is about. `hole_to_bend`
   is not changed by this ADR (the brief limits the decision to the two rules
   above; extending it is a separate proposal). *The `hole_to_bend` part is
   superseded by ADR 0083: it also measures at the countersink.*

8. **Old runs.** A `spatial.json` written before ADR 0073 has no conical
   features, so no bore has a countersink and every rule gives exactly the
   result it gives now.

## Options considered

- **Report the cone as its own feature in the edge and web rules** (give it a
  radius of `diameter_major / 2`). Rejected: one hole would be reported twice,
  and in `min_web` the cone would pair with its own bore.
- **Look the countersink up only among the selected features.** Simpler, but
  `kind: cylindrical_hole` (a common scope for hole rules) and
  `exclude_detected: true` would silently bring back the bore-wall
  measurement. Rejected.
- **Change `features` to list the bore and the cone.** Changes the meaning of
  an existing key that callers read as "the judged features". Rejected for an
  added `countersinks` key.
- **Also widen `min_hole_diameter`.** Rejected: the minimum hole limit is
  about the drilled or cut bore; a countersink does not make a small drill
  safe.

## Success criteria

- The example above (4 mm bore, 8 mm countersink, centre 5 mm from an edge)
  reports a `hole_to_edge` clearance of 1 mm and names the countersink; in
  the flat frame too.
- Two countersunk holes whose bores are far enough apart but whose
  countersinks nearly meet give a `min_web` violation with the surface gap,
  naming both countersinks.
- The countersink is found when the check filters `kind: cylindrical_hole`
  or sets `exclude_detected: true`.
- `min_hole_diameter` still reports the bore diameter.
- A kernel test runs a real countersunk plate through `cadx run` and
  `cadx evaluate` and sees the surface clearance.
- Every existing DFM test passes without an assertion change; fast suite,
  ruff, and mypy are clean.

## Failure criteria

- A plain (not countersunk) hole changes its reported distance by any amount,
  or a violation without a countersink gains or loses a key.
- A countersunk hole is reported twice by one rule.

## After Action Report

Red: 15 new tests in `tests/test_dfm_countersink.py` (14 kernel-free, 1
kernel). Against `dfm.py` before the change, 8 failed: the brief's example in
the object and flat frames, the widest-of-two case, both selection scopes
(`kind` filter, `exclude_detected`), both countersunk `min_web` cases, and
the kernel run (it passed the check at 3 mm). The 7 that passed pin behavior
that must not change: a plain hole's clearance and record, a plain pair's
web, a cone that does not widen its bore (two cases), the single report and
the bore-less cone, `min_hole_diameter`, and `hole_to_bend`.

Against the success criteria:

- Example: met. The 4 mm bore with an 8 mm countersink 5 mm from the edge
  reports `observed` 1.0 (was 3.0) and
  `countersinks: [{"feature": "feat.bore", "countersink": "feat.sink", "diameter": 8.0}]`,
  in the bounding-box frame and in the `frame: flat` frame.
- `min_web`: met. Two countersunk bores 10 mm apart report a 2 mm web (was
  6) naming both countersinks; a countersunk bore next to a plain one
  reports 4 mm naming one.
- Selection scopes: met for `kind: cylindrical_hole` and
  `exclude_detected: true`.
- `min_hole_diameter` reports the 4 mm bore; `hole_to_bend` keeps the bore
  radius.
- Kernel seam: met. A real 40 x 40 x 10 plate with a 4 mm hole countersunk
  to 8 mm, axis 5 mm from an edge, run through `cadx run` and
  `cadx evaluate`, fails `hole_to_edge` with `observed` 1.0 and names the
  detected bore and cone.
- Existing tests: no assertion changed. The DFM, conical-feature, render,
  BOM, manufacturability, sheet-DFM-frame, sheet-blank and detected-dedup
  files pass (kernel tests included), as do the fast suite, ruff, and mypy.

Failure criteria: none triggered. The plain-hole tests compare the whole
violation record, so a changed distance or an added key would fail them. A
countersunk hole gives one `hole_to_edge` violation, as the bore.

Implementation note: every rule now receives the countersink map as a fifth
argument (`dfm.RULES`); only the two rules above read it. The map is built
once per check from all features.
