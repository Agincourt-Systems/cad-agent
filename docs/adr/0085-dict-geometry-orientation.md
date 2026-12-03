# ADR 0085 — A rotation that dict geometry cannot apply fails

- **Status:** accepted; decision 5 is superseded for `center_of_mass` by
  ADR 0087, which moves a dict's center of mass with its placement position
- **Date:** 2026-12-02
- **Source:** LOG.md, 2026-12-01, "The 14 follow-up proposals implemented
  (ADRs 0078–0082)", proposal 9 (D9)

## Motivation

A publication whose object is a plain dict of geometry facts (the
kernel-free path of ADR 0014, `publish("arm", {"bbox": {...}}, placement=...)`)
accepts a placement with an orientation: a
`{"position": [...], "orientation": [rx, ry, rz]}` mapping or a build123d
`Location` with a rotation. `normalize.normalize_published` records the
orientation in `spatial.json` and translates the bounding box by the
position only. A `cadx run` of

```python
publish("arm", {"bbox": {"min": [0, 0, 0], "max": [40, 10, 4]},
                "mass_properties": {"volume": 1600.0, "center_of_mass": [20, 5, 2],
                                    "matrix_of_inertia": [[1, 0, 0], [0, 2, 0], [0, 0, 3]]}},
        placement={"position": [100, 0, 0], "orientation": [0, 0, 90]})
```

exits 0 and writes `placement.orientation: [0, 0, 90]` beside
`bbox: {min: [100, 0, 0], max: [140, 10, 4]}`, the unrotated box. A real box
with that placement has the bounding box `[90, 0, 0]` to `[100, 40, 4]`.
Every check that reads the bounding box (`dimension`, `clearance`, the
`interference` fallback, `view_cone`, the renderer summary) judges an
assembly the record says is not there. ADR 0081 set the rule that a
placement is never silently left unapplied; its decision 6 left this case
open.

The same run shows what the dict path does with its other facts today: the
bounding box is the only fact a placement moves. `mass_properties` is copied
verbatim, so `center_of_mass` stays at `[20, 5, 2]`, outside the translated
box, and the assembly aggregate reports that point. `matrix_of_inertia` is
copied verbatim. A feature published with `publish_feature(...,
source_object="obj.arm")` is never moved by a placement, for dict geometry
and for real shapes alike, so features are outside this question.

Mates have the same gap. For a dict child, `_mate_placement` computes
`parent + target - anchor + travel` from the frames' positions alone. A frame
with a rotation (a `Location` anchor or target, an orientation mapping, or a
real parent placed with a rotated `Location`) is dropped silently, while
`mate.anchor` and `mate.target` in `spatial.json` record the rotation.

## Decision

1. **Option (b): a rotation on dict geometry is a named error.** The
   harness does not rotate dict facts. The reason is `center_of_mass`: a
   placement maps a part point `p` to `R p + t`, so rotating the center of
   mass soundly requires translating it too, and today a translation leaves
   it in place. Translating it would change the artifacts of every dict
   design that carries a center of mass and a translated placement with no
   rotation, which the zero-orientation criterion below forbids, and
   rotating it without translating it is a partial transform. A record that
   is partly rotated is worse than an error. Two further facts point the
   same way: the dict is open (every key the author writes is copied to
   `spatial.json` verbatim, so the harness cannot know every positional
   fact a dict carries), and a rotated synthetic mate would need Euler
   composition without the kernel, a second rotation implementation beside
   build123d's.
2. **What counts as a rotation.** A placement or mate frame whose recorded
   orientation (`placement_record`, degrees) has any component with
   absolute value above 1e-9 degrees. The threshold matches
   `placement._own_placement_is_nonidentity` (ADR 0053). It accepts
   build123d's signed-zero identity `(-0.0, 0.0, -0.0)` and the rounding
   residue of a composed identity `Location`; a rotation of 1e-9 degrees
   moves a corner of a 1 m part by less than 2e-8 mm, far below the
   1e-6 mm comparison tolerance of `cadx compare`.
3. **Placement.** `normalize_published` reads a dict's placement through a
   new `placement.translation_only(placement, name)`, which returns the
   position and raises `ValueError` for a rotation. The message starts with
   the field name, as ADR 0072 set, and says that dict geometry is
   translated only and how to proceed:
   `object 'arm' placement orientation [0.0, 0.0, 90.0] cannot be applied:
   dict geometry is translated only (ADR 0085); give the bbox already
   rotated with a position-only placement, or publish a build123d shape`.
   The run fails in the worker like every placement error of ADRs 0072 and
   0081 (`status: "error"`, exit 1, the `ValueError` in `diagnostics.json`
   `errors`). The position is validated first, so a two-component position
   keeps its ADR 0072 message.
4. **Mates.** The synthetic branch of `_mate_placement` reads the anchor,
   the target, and the parent placement through the same function. A
   rotated frame raises, and `resolve_mates` turns the error into a
   `mate_failed` warning that names the frame and leaves the child unplaced,
   as for every mate failure (ADR 0024). The rule covers the parent too: a
   dict child of a real part placed with a rotated `Location` is rotated in
   the real assembly. The translation arithmetic is exact only when every
   frame is unrotated, so frames whose rotations would cancel are rejected
   as well. Revolute and cylindrical mates on dict geometry already fail.
5. **Unchanged.** A placement or frame with zero orientation produces
   bit-identical artifacts: the same bounding box, the same untouched
   `mass_properties`, `topology`, `volume`, and other keys, and the same
   `placement` record, including a recorded `[0.0, 0.0, 0.0]` or signed
   zeros. `bbox.size`, `topology`, and `volume` are invariant under a rigid
   motion, so no accepted run could change them. Real shapes do not reach
   the new function. `_location_from` is unchanged: it handles only real
   shapes, and a synthetic mate never resolves to a rotated placement (it
   returns a 3-list, and after this ADR only from unrotated frames).

## Options considered

- **(a) Rotate the dict geometry.** Replace the bounding box with the
  axis-aligned box of the rotated box, and rotate the center of mass and
  the inertia tensor (`R I Rᵀ`). An agent testing without the kernel would
  get the bounding boxes the kernel gives. Rejected for the center of mass
  (decision 1). Applying it only to dicts that carry no center of mass was
  considered and rejected: one placement would mean two things depending on
  which keys a dict happens to carry, and the open key set leaves the
  "no other positional fact" test unprovable.
- **Translate the center of mass as well, then do (a).** Fixes a second
  defect but changes the artifacts of zero-orientation runs. Out of scope;
  recorded as a proposal.
- **A warning instead of an error.** The run would still report checks on
  the wrong assembly. Rejected, as in ADR 0081.
- **Drop `orientation` from the mapping form.** A zero orientation is valid
  today and must stay bit-identical. Rejected.

## Success criteria

- A `cadx run` of dict geometry with a placement orientation that has any
  component above 1e-9 degrees (as a mapping, or as a build123d
  `Location`) exits 1 with a `ValueError` naming
  `object '<label>' placement orientation` and saying the geometry is
  translated only.
- A zero orientation, signed zeros, or a residue at or below 1e-9 degrees
  runs, and the object record equals today's exactly (pinned by literal).
- A dict child mated with a rotated anchor or target frame, or to a real
  parent placed with a rotated `Location`, gets a `mate_failed` warning
  naming the frame and has no `placement`; with unrotated frames it is
  placed as before.
- Every existing placement, mate, and assembly test passes unchanged.

## Failure criteria

- Any change in the artifacts of a run whose parts are real shapes.
- Any change in the artifacts of a dict run whose placements and mate
  frames have zero orientation.
- A dict run with a rotated placement that still succeeds.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_dict_geometry_orientation.py` adds 31 tests: 27
  kernel-free (`translation_only` forms and threshold, `normalize_published`
  with a `Location` stand-in, `cadx run` of rotated and unrotated dict
  placements, synthetic mates with rotated and unrotated frames) and 4
  kernel (a rotated `Location` on dict geometry, unrotated `Location`, `Pos`,
  and composed-identity placements, a dict child of a real parent placed
  with a 30 degree `Location`, a rotated `Location` target). Against the
  code before the change, 23 failed. The 8 that passed pin unchanged
  behavior: the five zero-orientation runs whose object record must equal a
  literal of today's record (zero, signed zeros, a 1e-10 degree residue, no
  orientation, a list), the identity stand-in, the prismatic dict mate, and
  the unrotated kernel `Location`s.
- **What the user sees.** The motivating run now exits 1 with empty stderr
  and one `ValueError`:
  `object 'arm' placement orientation [0.0, 0.0, 90.0] cannot be applied:
  dict geometry is translated only (ADR 0085); ...`. A dict child mated to a
  `Box` placed with `Location((0, 0, 3), (0, 0, 30))` gets a `mate_failed`
  warning starting `mate of 'arm' parent 'base' placement orientation` and
  no `placement`, where it was placed at the parent's position plus the
  target as if the parent were unrotated.
- **Bit-identical artifacts.** Two designs were run before and after the
  change and every file compared byte for byte: six dict parts with zero,
  signed-zero, absent, and list placements and two chained synthetic mates
  with zero-orientation mapping frames (all four files identical); and a
  kernel design with a rotated real `Box`, a revolute real child of it, dict
  parts placed with `Location((5, 0, 0))` and `Pos`, and a dict child mated
  with unrotated `Location` frames. In the second, `spatial.json`, the STL
  and GLB files, and `diagnostics.json` (after replacing the run directory
  name in its export paths) are identical; the STEP and DXF files differ
  only in their embedded write timestamps.
- **Existing tests.** No assertion changed. Fast suite: 1073 passed, 24
  skipped. Kernel run of every `test_assembl*`, `test_mate*`,
  `test_placement*`, `test_vector_validation`, `test_kinematic_joints`,
  `test_sheet_metal_placement`, every file that contains `placement=` or
  `mate(`, and the new file (23 files): 230 passed. `ruff check src tests`
  and `python3 -m mypy` clean.
- **Files outside `placement.py` and `normalize.py`.** None in `src/`.
- **Left open.** A dict's `center_of_mass` is not moved by a translation
  either (option (a) depends on fixing that first), and a mapping mate frame
  `{"position": ..., "orientation": ...}` on a real shape is applied as a
  translation by `_location_from` while `mate.anchor`/`mate.target` record
  its orientation. Both are reported as proposals.
