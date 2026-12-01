# ADR 0064 — Sheet-metal bend validity

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-11-24 full code review, proposal 7

## Motivation

`cadx.sheetmetal.bend_chain` accepts bends that its folded-solid model cannot
represent, and exports the broken solid.

The ADR 0034 model traces the neutral centreline with arcs of radius
`rho = inside_radius + k_factor * thickness` and thickens it by `thickness / 2`
to each side. The inside fibre of the folded solid therefore has radius
`r_i = inside_radius + (k_factor - 0.5) * thickness`, not `inside_radius`.
For inside radius 0.2, k-factor 0.33, and thickness 3, `r_i = -0.31`: the
solid self-intersects, `is_valid` is False, and `publish_sheet_metal` writes
it to STEP, STL, and GLB anyway. Mass, clearance, and interference results
computed from that solid are meaningless.

Three more input defects share the boundary:

- `angle_deg <= 0` raises a raw OCCT error (`StdFail_NotDone`,
  `Standard_NullObject`) that names nothing the author wrote.
- A missing bend key raises a bare `KeyError`; a non-numeric value raises a
  bare `TypeError` or `ValueError` with no bend index.
- The docstrings call the flange inputs "outside flange lengths". They are
  straight-leg lengths: each folded leg keeps its flat length and the bend arc
  is added at the corner, so a single 90 degree bend has the bounding box
  `(flange_a + rho + thickness / 2, width, flange_b + rho + thickness / 2)`.

## Measurements that set the thresholds

A probe built `bend(40, 25, ...)` across radius, k-factor, thickness, angle,
and direction (scripts kept out of the repo; results here).

1. **Inside radius.** With `r_i < 0` the solid builds with `is_valid` False.
   With `|r_i|` between about 1e-6 and 3e-5 mm the trace raises
   `Standard_NullObject`. `r_i = 0` exactly happens to build, but one ulp
   either side fails, so it is not a usable boundary.
2. **Small arcs.** Small angles fail erratically, and the failures are
   governed by the inside-fibre arc length `L_i = r_i * radians(angle_deg)`:
   over 300 cases (thickness 0.05 to 3, `r_i` 0.001 to 0.1, angle 0.05 to 5
   degrees, both directions) every failure had `L_i <= 8.7e-5` mm. The
   neutral and outer arc lengths do not separate the failures (failures up to
   0.13 mm neutral arc). Some arcs far below that band build, because OCCT
   merges them away, so there is no lower safe band to rely on.
3. **Upper angle.** Up to 180 degrees every case built a valid solid. Above
   180 the second leg turns back toward the first, and validity depends on
   leg length (181 degrees valid and 200 degrees invalid with a 25 mm leg).
   180 degrees (a hem) is also the physical limit of a press brake.
4. **Zero-length legs and closed chains.** A zero-length leg raises
   `StdFail_NotDone`. Three 90 degree `up` bends with long legs fold the last
   leg through the first. Neither is a per-bend property, so neither has a
   per-bend rule.

## Decision

1. **Keep the ADR 0034 geometric model.** The folded solid is unchanged for
   every bend this ADR accepts, so developed lengths, bend lines, bend tables,
   volumes, and bounding boxes of existing designs do not move.
2. **One validity rule per bend.** `bend_chain` rejects bend `j` unless
   `r_i * radians(angle_deg) >= 0.01` mm, where
   `r_i = inside_radius + (k_factor - 0.5) * thickness`. This one rule covers
   both negative or zero inside fibres and arcs too short for the kernel. The
   constant 0.01 mm is 100 times the largest failing arc observed (8.7e-5 mm)
   and is far below any fabrication tolerance (about 0.1 mm). The
   `ValueError` names the bend index, `inside_radius`, `k_factor`,
   `thickness`, `angle_deg`, the resulting `r_i`, and the smallest inside
   radius that passes, `(0.5 - k_factor) * thickness + 0.01 / radians(angle_deg)`,
   rounded up to 0.001 mm so the printed value itself passes.
3. **Input checks with the key named.** `angle_deg` must satisfy
   `0 < angle_deg <= 180`; the error names that range. A missing
   `angle_deg`, `inside_radius`, or `k_factor`, or a value that is not a
   finite real number (including booleans, NaN, and infinity), raises a
   `ValueError` that names the bend index and the key. A bend that is not a
   mapping raises a `ValueError` with its index. A negative `inside_radius`
   is rejected: it has no physical meaning, and without this check a
   k-factor above 0.5 would let the rule in point 2 accept it and print a
   negative "smallest inside radius".
4. **Backstop.** After the folded solid is built (holes included), a kernel
   exception or `is_valid` False raises a `ValueError` that says the folded
   solid is not valid and names the likely causes (a zero-length leg, or legs
   that cross after folding). An invalid solid is never returned.
5. **Wording.** Docstrings and README call `flanges`, `flange_a`, and
   `flange_b` straight-leg lengths and state the folded bounding-box formula
   once.

## Options considered

- **Draw the solid at the true inside radius** (inside fibre at
  `inside_radius`, neutral arc at `inside_radius + k_factor * thickness`).
  This would make any `inside_radius >= 0` valid and would match the
  fabricated part's inside surface. It is deferred. The trace builds a
  centred band, so it would need an offset construction, and Pappus volume
  conservation (ADR 0034) would then hold only if the leg lengths change.
  Every existing bent design would change its folded bounding box by
  `(0.5 - k_factor) * thickness` per bend corner (0.18 mm per corner for the
  common t = 3, k = 0.44 case), and its volume, centre of mass, and every
  check pinned to them would shift. That is a model change for its own ADR.
- **Separate rules for radius and angle** (`r_i >= c` and
  `angle_deg >= 1`). Rejected: the measurements show the failures follow the
  arc length, so two independent limits are either unsafe (a 1 degree bend on
  0.1 mm foil fails) or reject valid bends.
- **Backstop only.** Rejected as the only defence: its message cannot tell
  the author which value to change.
- **Allow angles above 180 degrees and rely on the backstop.** Rejected: the
  answer would depend on leg length, and no press brake forms past a hem.

## Success criteria

- The review's example (inside radius 0.2, k-factor 0.33, thickness 3) raises
  a `ValueError` naming bend 0 and the smallest radius, and that radius
  builds a valid solid.
- `angle_deg` of 0, -10, and 181 raise a `ValueError` naming
  `0 < angle_deg <= 180`; 180 builds a valid solid.
- Missing keys and non-numeric, boolean, NaN, and infinite values raise a
  `ValueError` naming the key and bend index.
- A grid over inside radius, k-factor, thickness, angle, and direction:
  every accepted bend builds a solid with `is_valid` True, and every rejected
  bend raises the rule's `ValueError`.
- A closed chain that folds through itself raises the backstop `ValueError`.
- All existing sheet-metal, DXF, flat-registry, DFM, and CLI tests pass
  unchanged.

## Failure criteria

- Any accepted bend whose folded solid is not valid.
- Any change in developed length, bend-line position, volume, or bounding box
  for a design that built a valid solid before this ADR.
- A rejection message that does not name the bend and the value to change.

## After Action Report

All success criteria are met. `tests/test_sheet_metal_bend_validity.py` adds
185 tests; before the change 72 of the first 182 failed (every rejection,
message, and backstop test) and the 110 accepted grid cases passed, which is
the intended "accepted geometry is unchanged" pin. After the change all 185
pass in about 7 s.

- **Threshold.** A wider probe than the test grid (thickness 0.05 to 25 mm,
  k-factor 0 to 1, angle 0.01 to 180 degrees, both directions, four radii
  per cell at and above the threshold) accepted 6,912 bends and every one
  built with `is_valid` True. The same probe at a ten times smaller
  threshold (0.001 mm) also had no failures, so the 0.01 mm rule has at
  least a tenfold margin on that grid. Bends at half the threshold still
  built in all 1,400 probes, so the rule rejects some bends the kernel could
  build; the cost is an inside radius at most 0.01 / radians(angle) mm larger
  than strictly needed (0.0064 mm at 90 degrees).
- **Backstop.** Self-crossing chains do not always raise in the kernel: three
  `up` bends that fold the last leg through the base build a solid with
  `is_valid` False, and two colliding `up` hems raise `StdFail_NotDone`. Both
  now raise the backstop `ValueError`. A chain whose last leg passes beside
  the base without touching it is valid and still builds.
- **Unchanged geometry.** No existing test assertion changed. The sheet-metal,
  DXF, flat-registry, DFM, BOM, and CLI files listed in the final report pass.
- **Deviation.** The brief did not ask to reject a negative
  `inside_radius`; decision 3 explains why the rule needs it. Numeric values
  are accepted as any `numbers.Real` (numpy scalars included), not only
  `int` and `float`, so designs that compute bends with numpy keep working.
