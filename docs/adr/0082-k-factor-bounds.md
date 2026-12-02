# ADR 0082 — The k-factor lies between the faces of the sheet

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, "The 16 follow-up proposals implemented
  (ADRs 0069–0077)", proposal 11 (C11)

## Motivation

The k-factor `k` is the position of the neutral axis through the sheet, as a
fraction of the thickness `t` measured from the inside face. `bend_chain`
uses it for one thing (ADR 0075 decision 1): the bend allowance
`BA = radians(angle) * (inside_radius + k * t)`, which sets the developed
length, the bend-line positions, the flat DXF, and the hole positions in the
flat frame.

`sheetmetal._validate_bend` accepts any finite `k` for which the neutral
radius `inside_radius + k * t` is not negative. Two unit mistakes pass:

- a percentage, `k_factor=44` for 0.44;
- the neutral-axis offset in mm, `k_factor=1.32` for 0.44 on 3 mm stock.

On a 90 degree bend with inside radius 3 mm and thickness 3 mm, `k = 44`
gives a bend allowance of 212 mm instead of 6.8 mm, and `k = 1.32` gives
10.9 mm: the flat pattern is silently too long and every bend line after the
first is in the wrong place. A negative `k` with a large enough radius (for
example `k = -0.5`, `inside_radius = 3`, `t = 3`) also passes, with the
neutral axis outside the material on the inside.

A third mistake sits inside any range derived from the definition: DIN 6935
uses a correction factor that is twice this k-factor (its value 1 is 0.5
here, its typical 0.6 to 0.9 is 0.3 to 0.45 here). A DIN value passed as
`k_factor` lands between 0.5 and 1 and doubles the neutral offset.

## Decision

1. **Hard bound from the definition.** `k_factor` must satisfy
   `0 <= k_factor <= 1`. The neutral axis then lies within the material or
   on one of its faces. Both ends are accepted: 0 (neutral axis on the
   inside face) and 1 (on the outside face) are the limits of the
   definition, give a finite, well-defined allowance, and are not a unit
   mistake of either common kind (a percentage of 0 or 1 percent and an
   offset of 0 or `t` mm would be the same numbers' meaning only by
   coincidence). Values outside the interval are a `ValueError` naming the
   bend index.
2. **Error message.** It states the definition, the accepted range, and
   the typical air-bending range (0.3 to 0.5). Above 1 it gives both
   conversions for the value received: as a percentage (`k / 100`) and as
   an offset in mm (`k / t`). Below 0 it says the neutral axis would be
   outside the material on the inside.
3. **Advisory range as a warning.** A `k_factor` above 0.5 is accepted and
   adds a `k_factor_unusual` warning. Bending theory puts the neutral axis
   on the compressed (inside) half of the sheet, so measured air-bending
   values lie between about 0.25 and 0.5; a value above 0.5 is most often a
   DIN 6935 correction factor. Other CAD tools accept the whole 0 to 1
   range, so an error at 0.5 would reject input the author may mean. The
   warning names the bend, the value, and the DIN conversion (`k / 2`).
   - `bend_chain` records it on the returned part as
     `SheetMetalPart.warnings` (a list of
     `{"type", "bend", "k_factor", "message"}` records, empty by default).
   - `publish_sheet_metal` carries the list on the published entry's
     internal `flat` record, and `exports.export_sheet_metal` adds the
     part's `label` and returns it with its other warnings, so it reaches
     `diagnostics.json` `warnings` through the existing channel.
   - 0.5 itself does not warn: it is the theoretical value for a large
     radius and DIN's factor 1.
4. **One site.** Every k-factor enters through `_validate_bend`: `bend`
   builds a one-bend chain, `bend_chain` validates each bend spec (there is
   no separate per-bend override path), and the package has no material
   default or k-factor table. The bound and the advisory are applied there.
5. **The ADR 0075 neutral-radius rule is removed.** With `inside_radius >=
   0` (ADR 0064) and `k_factor >= 0`, `inside_radius + k_factor * t` cannot
   be negative, so that check can no longer fire.
6. **How this differs from the removed ADR 0064 limit.** ADR 0064 bounded
   `k_factor` jointly with `inside_radius`, `thickness`, and `angle_deg`
   through the inside fibre of the traced solid, so a small radius with a
   small k-factor was rejected because the solid could not be drawn.
   ADR 0075 removed that by drawing the folded solid at the true inside
   radius. This rule depends on `k_factor` alone, never on the radius,
   thickness, or angle, and never on whether the folded solid can be built:
   every `k` in `[0, 1]` is accepted with every `inside_radius >= 0`, and
   the folded solid stays independent of `k`.

## Options considered

- **Open interval `0 < k < 1`.** The faces are where the strain changes
  sign in the limit, so excluding them has no physical basis that the
  closed interval lacks, and `k = 0` is used by an existing test grid as
  the bend-allowance idealisation `BA = angle * R`. Rejected.
- **Error above 0.5.** Catches DIN values, but rejects input other tools
  accept and that a design may use deliberately. Rejected in favour of the
  warning.
- **No advisory.** Leaves the DIN factor-of-two mistake silent. Rejected.
- **Warn by Python `warnings.warn`.** The worker does not capture Python
  warnings, so nothing would reach `diagnostics.json`. Rejected.
- **Record `k_factor` in `bends.json` and warn from the bend table.**
  Changes `bends.json` for every existing design. Rejected.

## Success criteria

- `k_factor` of 44, 1.32, 1.0001, -0.01, and -0.5 raise a `ValueError` that
  names the bend, `k_factor`, and `0 <= k_factor <= 1`; the above-1 cases
  give both conversions (44 gives 0.44 as a percentage; 1.32 on 3 mm stock
  gives 0.44 as an offset). These run without build123d.
- `k_factor` of 0, 0.44, 0.5, and 1 are accepted; 0.5 and below produce no
  warning; above 0.5 (0.8, 1) produce one `k_factor_unusual` warning per
  bend, on `SheetMetalPart.warnings` and, through `cadx run`, in
  `diagnostics.json` with the part's label.
- Every existing sheet-metal test passes. The k-factors in use are 0, 0.25,
  0.3, 0.33, 0.4, 0.44, 0.5, and 0.8 (accepted), -0.5 (a test that expects
  a rejection naming `k_factor`), and 0.9 (a test that expects a rejection
  for a negative inside radius, which still fires first).

## Failure criteria

- A design with `0 <= k_factor <= 0.5` produces different artifacts
  (developed length, DXF, `bends.json`, folded solid, or warnings).
- A `k_factor` above 1 or below 0 builds a part.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_k_factor_bounds.py` adds 16 tests: 9 kernel-free
  (five out-of-range values, the percentage and offset conversions, the
  negative-value message, and the warning on a missing DXF exporter) and 7
  kernel (four usual values with no warning, two warnings in a three-bend
  chain, the warning in `diagnostics.json` through `cadx run`, and the
  warning on a failed DXF export). The first 14 written all failed against
  the code before the change (no bound, no `warnings` attribute); the two
  export-path tests, written with the `exports.py` change, failed with that
  change reverted.
- **Messages.** `k_factor=44` names `bend 0`, the definition, the range,
  and "as a percentage, use k_factor=0.44"; `k_factor=1.32` with
  `thickness=3` gives "as the neutral-axis offset in mm, use
  k_factor=0.44"; `-0.5` says the axis is outside the material on the
  inside and offers no conversion.
- **Existing designs.** No existing assertion changed. The k-factors in
  the test files are 0, 0.25, 0.3, 0.33, 0.4, 0.44, 0.5, and 0.8 (the
  ADR 0064 grid, accepted with a warning that no grid test reads), plus
  -0.5 (`test_negative_neutral_radius_is_rejected`, which still sees a
  `ValueError` naming bend 0 and `k_factor`) and 0.9 with a negative inside
  radius (still rejected by the inside-radius check first). Values at or
  below 0.5 produce the same part, `bends.json`, DXF, and no warning; the
  only new key is the internal `flat["warnings"]` list, which no artifact
  serializes.
- **Runs.** Fast suite: 758 passed, 22 skipped. Kernel run of every
  `test_sheet_metal*`, `test_zero_radius_bend_detection`, and every other
  file that imports `cadx.sheetmetal` or calls `publish_sheet_metal`
  (`test_dxf_export`, `test_sheet_dfm_frames`, `test_bom`,
  `test_detected_feature_dedup`, `test_duplicate_label`,
  `test_input_exit_contract`, `test_manufacturability`,
  `test_sheet_blank_metadata`): 488 passed. No `tests/test_bend*.py` file
  exists. `ruff check src tests` and `python3 -m mypy` clean.
- **Files outside `sheetmetal.py`.** `registry.publish_sheet_metal` copies
  `part.warnings` into the entry's `flat` record (3 lines);
  `exports.export_sheet_metal` returns them, labelled, on all three return
  paths (decision 3).
