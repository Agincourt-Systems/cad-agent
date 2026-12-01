# ADR 0066 — Convex/concave cylinder classification and merge of detected facts

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-11-24 full code review, proposals 8 and 9

## Motivation

**Classification (proposal 8).** `inspector._detected_topology_features`
names a full cylindrical face `cylindrical_hole` when its axial extent spans
the part's bounding box along the axis, and `cylindrical_boss` otherwise. That
test cannot tell material outside the surface (a boss) from material around it
(a hole). Three different features get the same label:

- a real boss standing proud of a face (`cylindrical_boss`, correct);
- a blind 8 mm hole in a 20 mm block (`cylindrical_boss`, wrong);
- a 6 mm through hole in the 4 mm flange of a 60 x 30 L bracket
  (`cylindrical_boss`, wrong, because the flange is shorter than the part).

The reverse error also exists: a solid shaft, whose cylinder spans the part,
is reported as a `cylindrical_hole` with `through: true`. The DFM rules in
`dfm.py` hide the first error by treating every `cylindrical_boss` as a hole
(`_CYLINDRICAL` feeds `hole_to_edge`, `min_web`, and `hole_to_bend`), so a
real boss near an edge fails `hole_to_edge`, while `min_hole_diameter` (which
reads only `cylindrical_hole`) never sees a blind hole at all.

**Merge (proposal 9).** `inspector._merge_features` keeps an explicit
publication and drops the detected feature that confirms it (ADR 0012). The
detected record carries facts the publication often omits: `axis`, `through`,
and now `convex` and `depth`. The `cadx init` starter publishes its two holes
with only `diameter` and `center`, so a `feature_alignment` check on them fails
with "has no usable 'axis'" although detection measured that axis.

## Decision

1. **`convex` on every detected full cylinder.** The face's outward surface
   normal at its parametric midpoint (`Face.normal_at(0.5, 0.5)`, which honours
   the face orientation) is compared with the radial direction from the axis to
   that point. A positive dot product means the normal points away from the
   axis: material is inside the surface, the cylinder is convex. Otherwise it is
   concave. Partial cylinders (slot ends, fillets, bend arcs) are not reported
   as features and do not get the flag; slot records are unchanged.

2. **Kind from convexity, not from span.** A convex full cylinder is a
   `cylindrical_boss` with `height` (its axial extent) and `through: false`. A
   concave full cylinder is a `cylindrical_hole` whatever its depth.

3. **`through` means open at both ends.** For each end of a concave cylinder,
   four probe points are placed 0.001 mm beyond the end along the axis, on a
   circle of radius `r - 0.001 mm` around it, 90 degrees apart. The end is
   open when no probe lies inside any solid of the shape (an OCCT
   `BRepClass3d_SolidClassifier`, one per solid, reused for every probe; a
   probe outside the solid's bounding box skips it). `through` is true when
   both ends are open. A hole that is not through also reports `depth`,
   its axial extent in mm. The probes sit just inside the wall rather than on
   the axis so that a shoulder closes the end:
   - Through hole in a flange of a larger part: `through: true`.
   - Blind hole: `through: false`, `depth` = drilled depth.
   - Counterbore: the narrow bore opens into the counterbore at one end and
     out of the part at the other, so `through: true`. The wide counterbore
     ends on the annular shoulder, so `through: false` and `depth` is the
     counterbore depth. In words: `through` on the wide part says whether the
     counterbore cylinder itself is open at both ends, not whether a fastener
     passes through the part; the narrow bore answers that.
   - Countersink: conical faces are not detected. The cylindrical part of a
     countersunk hole opens into the cone, so it is `through: true` when the
     hole goes through.
   - An enclosed cylindrical cavity: `through: false`.
   The probes use the same axis-aligned frame as the full-cylinder test, so a
   tilted part keeps its classification (the 2026-11-24 fix).

   Explicit hole publications, including the ADR 0040 `holes=` records
   (`cylindrical_hole`, `axis=[0,0,1]`, `through=True` in the flat-pattern
   frame), are not touched by detection and keep their meaning. Their folded
   re-detections now arrive as `cylindrical_hole` rather than
   `cylindrical_boss`; the ADR 0051 suppression already accepts both kinds.

4. **What changes in records.** Through holes in plates, real bosses, slots,
   and planar datums keep their kinds, values, and ids; each full-cylinder
   record gains `convex`. These records change kind:
   - blind holes, holes through a flange shorter than the part, and both
     cylinders of a counterbore: `cylindrical_boss` (with `height`) becomes
     `cylindrical_hole` (with `depth` when not through);
   - convex cylinders that span the part (a shaft, a pin):
     `cylindrical_hole` with `through: true` becomes `cylindrical_boss` with
     `through: false` and `height`.
   Detected ids are `feat.auto_<label>_<kind>_<n>`, with `n` counted per kind
   in face order. A reclassified feature therefore changes its own id (for
   example `feat.auto_block_cylindrical_boss_1` becomes
   `feat.auto_block_cylindrical_hole_1`), and later features of both kinds on
   the same part renumber. `cadx bom` hole counts now include blind holes.

5. **DFM rules stop treating a boss as a hole.** `hole_to_edge` and `min_web`
   consider `cylindrical_hole` and `slot`; `hole_to_bend` considers
   `cylindrical_hole`. `min_hole_diameter` already read only
   `cylindrical_hole`. A real boss is no longer measured by hole rules; a blind
   hole is, because it is now a `cylindrical_hole`. Rule names and their
   parameters are unchanged.

6. **Merge keeps explicit values and adds detected facts.** When a detected
   feature confirms an explicit one (the ADR 0012 match), the explicit record
   keeps every key it states and gains each detected key it lacks, except
   `id`, `kind`, `detected`, and `source_object`. The added keys are listed,
   sorted, in `detected_fields`, which is present only when at least one key
   was added.
   - `detected` is excluded because `exclude_detected: true` (ADR 0051) would
     otherwise drop the publication.
   - `source_object` is excluded because matching ignores position along the
     axis, so an unsourced publication can match coaxial holes on several
     stacked parts; attributing it to the first one would be a guess.
   - Matching still compares against the publication as stated, so a fact
     added by one detection cannot change which later detections match. A
     second confirming detection fills only keys that are still missing.
   - The ADR 0051 folded-frame re-detection of an authored sheet hole adds no
     facts: its axis and center are in the folded frame, the publication's in
     the flat frame.
   A publication that detection does not confirm is unchanged.

## Options considered

- **Convexity by point probe** (is a point just outside the surface, radially,
  inside the solid?). Equivalent on valid solids, but costs a classifier call
  per face. The face orientation is already in the BREP; used instead.
- **`through` from an on-axis probe** at each end. Simpler, but the axis of a
  counterbore's wide part runs into the narrow bore, so the wide part would be
  `through: true` with nothing to say it is blind. Rejected for the ring of
  probes near the wall.
- **`through` from the bounding-box span** (current). Wrong for any hole in a
  part longer than the hole; the defect being fixed.
- **Keep bosses in the DFM hole rules.** Keeps a real boss failing
  `hole_to_edge`. The compensation existed only for misclassified holes.
- **Merge by replacing the publication with the detected record.** Loses the
  stable explicit id and authored values. Rejected; explicit values always win.
- **Copy every detected key including `source_object`.** Rejected for the
  stacked-part ambiguity above.

## Success criteria

- A blind hole is a `cylindrical_hole` with `convex: false`,
  `through: false`, and the drilled `depth`; a boss is a `cylindrical_boss`
  with `convex: true`; a hole through a short flange is
  `cylindrical_hole`, `through: true`; a counterbore gives a through narrow
  bore and a blind wide bore; a shaft is a `cylindrical_boss`.
- Every tilted-placement property in `tests/test_tilted_feature_detection.py`
  holds with the new classification.
- Each of `hole_to_edge`, `min_web`, `hole_to_bend`, and `min_hole_diameter`
  ignores a boss and measures a blind hole.
- The `cadx init` starter's holes reach `spatial.json` with a usable `axis`
  and `detected_fields`, and a `feature_alignment` check on them evaluates
  (no `error`) with the evaluator unchanged.
- An explicit value is never overwritten; an unconfirmed publication is
  byte-identical; `detected` and `source_object` are never copied.
- The listed feature, DFM, and contract test files pass.

## Failure criteria

- Any change to slot, planar-datum, or plate through-hole records other than
  the added `convex` key.
- A tilted placement that changes a feature's kind, `through`, `depth`, or
  `height`.
- A publication whose stated value is replaced by a detected one.
- An edit to `evaluate.py`, `cli.py`, `runner.py`, `registry.py`, or
  `sheetmetal.py`.

## After Action Report

Red: 28 new tests (`tests/test_cylinder_classification.py` 12,
`tests/test_detected_fact_merge.py` 7, `tests/test_dfm_boss_vs_hole.py` 9) plus
the updated blind-hole case in `tests/test_tilted_feature_detection.py` (3
placements). Before the change 23 of these 31 failed: every classification
test, the three tilted blind-hole cases, three of the four boss DFM cases, the
detected blind hole near an edge, and the four merge tests that expect added
facts (`KeyError: 'convex'`, `'axis'`, `'depth'`). The 8 that passed pin
behavior that must not change: the four hole rules already measured a
`cylindrical_hole`, `min_hole_diameter` already ignored bosses, and an
unconfirmed publication, a confirmation with nothing to add, and the ADR 0051
folded re-detection were already unchanged.

Against the success criteria:

- Classification: met. Blind hole `cylindrical_hole`, `through: false`,
  `depth` 10; boss `convex: true`, `height` 5; both L-bracket flange holes
  through; counterbore narrow bore through and wide bore blind with `depth` 4;
  countersunk hole through; enclosed cavity not through; shaft
  `cylindrical_boss` with `height` 30.
- Tilted placements: met. Every case in
  `tests/test_tilted_feature_detection.py` passes, and the new rigid-placement
  test gives identical kind, `convex`, `through`, `depth`, and `height` for the
  L bracket, counterbore, and blind-hole block under two placements.
- DFM: met for all four hole rules, each tested with a blind hole and a boss.
- Merge: met. The `cadx init` starter's holes reach `spatial.json` with `axis`
  `[0, 0, ±1]` and `detected_fields`; `feature_alignment` on them returns
  `axis_offset` 60, `axis_angle_deg` 0, and no `error`, with `evaluate.py`
  unchanged.
- No stated value overwritten, `detected` and `source_object` never copied:
  met (`test_explicit_values_always_win`,
  `test_confirmed_publication_gains_missing_detected_facts`).
- Listed files: 151 passed across the 17 files in the brief, plus 29 passed in
  `test_assembly_placement.py`, `test_graceful_evaluation.py`, and
  `test_parametric.py`. The full suite was not run (coordinator gate).

Failure criteria: none triggered. Plate through-hole ids and centers are
unchanged (`test_axis_aligned_detection_is_unchanged`); slots and datums are
unchanged; no file outside the ADR's scope was edited.

Cost: the end probes made detection slower. The first implementation used
`Solid.is_inside`, which builds a classifier per call: a 100-hole plate took
17 s against 0.03 s before. Reusing one classifier per solid, skipping it for
probes outside the solid's bounding box, and using four probes instead of
eight brought the same plate to 0.05 s, 100 blind holes to 0.13 s, and 100
holes through a flange of a larger part to 0.3 s. Tilted parts are slower
(0.6 to 2.6 s for 100 holes) because the probes fall inside the world
bounding box of a tilted part and reach the classifier.
