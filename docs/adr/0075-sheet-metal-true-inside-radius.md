# ADR 0075 — Sheet-metal folded solid at the true inside radius

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, proposal A9 (deferred as an option in
  ADR 0064)

## Motivation

`cadx.sheetmetal.bend_chain` builds the folded solid by tracing one path and
thickening it by `t / 2` to each side (ADR 0034). The traced bend arc has the
neutral radius `rho = inside_radius + k_factor * t`, so the folded inside
surface has radius `inside_radius + (k_factor - 0.5) * t`, not the
`inside_radius` the design states. For the common t = 3, k = 0.44, R = 3 bend
the folded part has a 2.82 mm inside radius.

Two consequences follow:

- The folded part is not the part the design declares. A fabricator, an
  interference check, and feature detection all see a radius that differs
  from `bends.json` by `(0.5 - k_factor) * t`.
- A small radius with a small k-factor has no valid solid. ADR 0064 turned
  that into a `ValueError` with a "smallest working radius" (for R 0.2,
  k 0.33, t 3: use R >= 0.517 mm), although a press brake forms R 0.2 on
  3 mm stock without difficulty.

## Measurements

Probes built `bend(30, 20, ...)` over thickness 0.05 to 25 mm, inside radius
0 to 100 mm, angle 1e-6 to 180 degrees, and both directions, with three
constructions of a cross-section whose inside arc has radius `R`, outside arc
`R + t`, and mid-surface arc `R + t / 2` (scripts kept out of the repo).

1. **Trace at the mid-surface radius** (the ADR 0034 trace with arc radius
   `R + t / 2`): 117 of 792 cases fail. `up` bends with `R` between 1e-7 and
   1e-2 mm raise `Standard_NullObject` from the inward offset, and hems with
   `R <= 1e-12` are invalid.
2. **One closed outline** (inside and outside boundaries joined by end caps,
   one `make_face`): 24 of 792 fail, all hems (180 degrees) with
   `R <= 1e-7`, where the two legs' inside faces coincide and the outline
   touches itself.
3. **Union of pieces** (one rectangle per leg and one annular sector per bend,
   fused in one 2-D sketch, then extruded): 0 of 792 fail, including closed
   hems (`R = 0`, 180 degrees), where the legs touch and fuse.
4. **Small-angle limit of the union.** Over 1,188 cases (thickness 0.01 to
   25, `R` 0 to 100, angle 1e-6 to 0.1 degrees) the failures (`Cannot build
   face(s)`) are separated exactly by the outside arc length
   `(R + t) * radians(angle_deg)`: every failure had at most 2.67e-7 mm, every
   success at least 3.14e-7 mm. The inside arc length does not matter;
   successes include inside arcs of 1e-14 mm and `R = 0`.
5. **Self-crossing chains.** The union fuses overlapping legs into a valid
   solid with less volume than the part has (a chain that folds its last leg
   through the base: 5046 instead of 5136 mm^3; two colliding `up` hems:
   3027 instead of 4148 mm^3), so `is_valid` no longer detects them. The
   cross-section area does.

## Decision

1. **Fixed dimensions.** The flange inputs stay straight-leg lengths and keep
   their stated lengths in the folded solid. The developed length, the flat
   profile, the bend lines, the bend table, and the hole positions in the flat
   frame do not change: the k-factor still sets the bend allowance
   `BA = radians(angle) * (inside_radius + k_factor * t)` and nothing else.
2. **Folded bend geometry.** Each bend region of the folded solid is an
   annular sector with inside radius `inside_radius` and outside radius
   `inside_radius + t`; its mid-surface radius is `m = inside_radius + t / 2`.
   An inside radius of 0 is a sharp inside corner (a circular sector of
   radius `t`).
3. **What moves.** At a bend of angle `theta`, the next leg starts at
   `m * (sin theta, 1 - cos theta)` from the end of the previous leg, measured
   along the previous leg's heading and toward the bend centre. ADR 0034 used
   `rho` in place of `m`, so the next leg, and every leg after it, moves by
   `(0.5 - k_factor) * t * (sin theta, 1 - cos theta)` per bend: a shift of
   length `2 * (0.5 - k_factor) * t * sin(theta / 2)`. At 90 degrees that is
   `(0.5 - k_factor) * t` along each of the two axes; at 180 degrees the hem
   gap grows from `2 * rho - t` to `2 * inside_radius`. Overall folded
   dimensions (thickness 3, width 30, inside radius 3, k-factor 0.44, all
   bends 90 degrees `up`, so `(0.5 - k) * t = 0.18` mm):

   | Part | ADR 0034 bounding box (mm) | This ADR (mm) |
   |---|---|---|
   | L, `bend(40, 25)` | 45.82 x 30 x 30.82 | 46.00 x 30 x 31.00 |
   | U, `bend_chain([30, 40, 30])` | 35.82 x 30 x 51.64 | 36.00 x 30 x 52.00 |

   The single-bend 90 degree bounding box is
   `(flange_a + inside_radius + t, width, flange_b + inside_radius + t)`.
4. **Construction.** The cross-section is the union of one rectangle per leg
   (zero-length legs contribute none) and one sector per bend in one 2-D
   sketch, extruded by the width (measurement 3). Holes are cut from the
   extrusion at each leg's pose as in ADR 0040; the leg poses come from the
   same walk that places the pieces, so a hole keeps its stated distance `u`
   from the start of its straight leg.
5. **Volume.** The folded volume is
   `t * width * (sum(flanges) + sum(radians(theta_j) * (R_j + t / 2)))` minus
   the holes. It no longer equals the blank volume: each bend adds
   `width * t^2 * radians(theta) * (0.5 - k_factor)`. For the L bracket above
   the volume grows from 6460.73 to 6486.17 mm^3 (+25.45 mm^3, +0.39 %).
   Mass and centre of mass follow the solid; nothing corrects for this,
   because the folded solid now has the part's real shape.
6. **Validity rules.** The ADR 0064 inside-fibre rule and
   `MIN_INSIDE_ARC_MM` are removed; the k-factor no longer affects whether a
   bend can be drawn. The rules that remain, each from a hazard:
   - `0 < angle_deg <= 180` and `inside_radius >= 0` (ADR 0064, unchanged).
   - The outside arc `(inside_radius + t) * radians(angle_deg)` must be at
     least `MIN_OUTSIDE_ARC_MM = 1e-4` mm. The kernel cannot build the face
     at or below 2.67e-7 mm (measurement 4); 1e-4 mm is 370 times that and far
     below any fabrication tolerance. The `ValueError` names the bend, the
     outside arc, and the smallest `angle_deg` that works at the given radius.
   - The neutral radius `inside_radius + k_factor * t` must be `>= 0`. With
     the k-factor rule gone, a negative k-factor could otherwise give a
     negative bend allowance, a developed length shorter than the legs, and a
     bend region whose end precedes its start. ADR 0064 rejected every such
     input through the inside-fibre rule, so no input it accepted is now
     rejected.
     *Replaced by ADR 0082: `0 <= k_factor <= 1`, which implies this rule
     when `inside_radius >= 0`.*
7. **Backstop.** A kernel exception or `is_valid` False still raises the ADR
   0064 `ValueError`. In addition, a cross-section whose area is smaller than
   the sum of its pieces by more than one part in 10^6 raises the same error:
   two legs overlap after folding (measurement 5). Legs that only touch, as in
   a closed hem, pass. A zero-length leg is no longer an error: ADR 0064
   measured it as a trace failure (`StdFail_NotDone`), not a property of the
   part, and the union builds it as a bend with no straight run. A real
   minimum flange is a DFM limit (`min_flange`), not a modelling one.
8. **Reported radius.** `bends.json`, the `bend` spatial features, and the
   `bend` check keep reporting the stated `inside_radius`; the detected inside
   cylinder of the folded solid now has that radius.

## Options considered

- **Keep the volume conserved by shortening the legs.** The flat pattern would
  stay, but the public inputs are straight-leg lengths (ADR 0064 decision 5),
  and a leg shorter than stated misplaces every hole on it. Rejected.
- **Trace at the mid-surface radius.** The smallest change to the code, but
  measurement 1 shows it fails for common inputs (`up`, R 0.001 to 0.01 mm).
  Rejected.
- **One closed outline.** Fails only for hems with `R <= 1e-7` and keeps the
  kernel's own self-crossing detection, but a closed hem is a real part
  (measurement 2). Rejected in favour of the union, which builds it.
- **Snap a tiny inside radius to a sharp corner.** Unneeded: the union builds
  any `R >= 0`.
- **Keep a k-factor rule for compatibility.** It no longer protects anything.
  Rejected.

## Success criteria

- A 90 degree bend's folded inside cylinder has radius `inside_radius`, and
  the outside cylinder `inside_radius + t`, within 1e-6 mm, for at least
  three (radius, k-factor, thickness) combinations including k 0.33 and 0.5.
- For the same inputs, developed length, bend table, bend lines, holes, and
  flat profile equal values captured from master before this change.
- The L and U bounding boxes match decision 3, and the folded volume matches
  decision 5.
- A hole on each side of a bend lies at its stated leg distance, its axis
  along the flange normal, and the cut removes a full prism.
- Every case of the ADR 0064 validity grid that it accepted still builds a
  valid solid, and the cases it rejected because of the k-factor build valid
  solids too.
- The review example (R 0.2, k 0.33, t 3) and a closed hem (R 0) build valid
  solids; the two ADR 0064 self-crossing chains still raise.
- Fast suite, the sheet-metal kernel test files, `ruff`, and `mypy` are clean.

## Failure criteria

- Any change in developed length or flat pattern for any input.
- An input ADR 0064 accepted that is now rejected or builds an invalid solid.
- A changed test assertion whose new value does not follow from decisions 3
  and 5.

## After Action Report

All success criteria are met; no failure criterion occurred.

- **Inside radius.** `tests/test_sheet_metal_true_inside_radius.py` measures
  the folded inside and outside cylinders at `R` and `R + t` within 1e-6 mm
  for five (R, k, t) combinations: (3, 0.44, 3), (1, 0.33, 2), (2, 0.5, 1.5),
  (0.2, 0.33, 3), and (5, 0, 0.8). The bend table's `inside_radius` equals
  the measured inside cylinder.
- **Flat pattern unchanged.** For seven inputs (L brackets at k 0.33, 0.44,
  0.5; a U channel; a mixed 135/45 degree up/down chain; an L with two holes
  and a cutout; a 180 degree hem), the developed length, bend table, bend
  lines, hole records, flat-profile area, flat edges, and flat bounding box
  equal values captured from master `83f023a`. The developed length, bend
  positions, and hole centres compare with `==`. Only the folded volume and
  bounding box changed, and not at all for k = 0.5.
- **Moved geometry.** The L and U boxes of decision 3 and a 135 degree bend's
  box computed by hand match the solids within 1e-6 mm. The same inputs at
  k 0.25 and 0.5 give identical folded solids.
- **Holes.** A hole on each side of a 90 degree bend has its cylinder axis
  along the flange normal, its centre at the stated leg distance `u` from the
  start of its leg (leg 1: `z = R + t + u`), material around it, and removes
  exactly `pi r^2 t`.
- **Volume.** L bracket (40/25, t 3, w 30, R 3, k 0.44): 6460.73 to
  6486.17 mm^3, +25.45 mm^3 (+0.39 %), equal to
  `w * t^2 * (pi / 2) * (0.5 - k)`.
- **ADR 0064 grid.** Of its 148 cases, 108 were accepted and 40 rejected; all
  40 rejections came from the inside-fibre rule. Under this ADR all 148 build
  valid solids with the decision 5 volume (40 changed from rejected to
  accepted). The grid now also has `R = 0` at every (t, k, angle, direction)
  cell, which builds, and both sides of the outside-arc limit.
- **Limit margin.** A probe over thickness 0.05 to 25, `R` 0 to 10, angle from
  the limit to 180 degrees, both directions, and two leg pairs built 2,100 of
  2,100 cases at `MIN_OUTSIDE_ARC_MM = 1e-4`, and 2,140 of 2,140 at a ten
  times smaller limit. No input ADR 0064 accepted is rejected now: its rule
  implied `(R + (k - 0.5) t) theta >= 0.01`, which with `(R + t) theta < 1e-4`
  needs `k > 100.5`; a negative neutral radius implied a negative inside
  fibre, which it rejected.
- **Changed assertions.** Seven assertions in `tests/test_sheet_metal_bend.py`
  (the 90 degree envelope used by three tests, and four volume identities)
  and four tests in `tests/test_sheet_metal_bend_validity.py` (the review
  example now builds, the chain-index test uses a short arc, the grid uses the
  new rule and volume, the zero-length leg builds) changed, each to a value
  from decisions 3, 5, 6, or 7.
- **Not changed here.** `inspector._bend_arc_flags` still pairs the bend's
  inside cylinder with the published radius within `0.5 * t`; it now matches
  exactly, but its docstring still describes the ADR 0034 radius
  `rho - t / 2`. That file belongs to another change.
