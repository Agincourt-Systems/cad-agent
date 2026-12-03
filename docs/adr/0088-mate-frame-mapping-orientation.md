# ADR 0088 — A mapping mate frame's orientation is applied to a real shape

- **Status:** accepted
- **Date:** 2026-12-03
- **Source:** LOG.md, 2026-12-02, "The 16 follow-up findings implemented
  (ADRs 0083–0085)", finding 3; ADR 0085, "Left open"

## Motivation

A mate frame (`anchor` or `target`, ADR 0024) may be a build123d `Location`,
an `[x, y, z]` sequence, or a `{"position": [...], "orientation": [...]}`
mapping. For a real shape, `placement._location_from` turns the frame into a
`Location`. It builds the mapping form from the position alone, so a mate

```python
publish("arm", arm, mate=mate(to="base", anchor=[0, 0, 0],
        target={"position": [10, 0, 0], "orientation": [0, 0, 90]}))
```

places the arm unrotated at `[10, 0, 0]`, while `spatial.json` records
`mate.target.orientation: [0, 0, 90]` (`placement_record` reads the mapping
in full). The same frame written `Location((10, 0, 0), (0, 0, 90))` rotates
the arm. Every check then judges an assembly the record contradicts, which
is the condition ADR 0081 ruled out for placements.

## Decision

1. **The orientation is applied.** For a real shape, a mapping frame is the
   `Location` with the same numbers: `{"position": p, "orientation": o}`
   means `Location(p, o)`, Euler angles in degrees in build123d's order, the
   convention every recorded `orientation` already has (ADR 0014). The
   record of the frame does not change; the placement, the mate's `origin`,
   and its joint axis now agree with it.
2. **A sequence frame is a position.** `[x, y, z]` has no orientation to
   state and is applied as before.
3. **A mapping without `orientation`, or with a zero one, is applied as
   before.** `Location(p, (0, 0, 0))` is `Location(p)`.
4. **Dict children are unchanged.** A rotated frame on a dict child stays a
   `mate_failed` warning (ADR 0085): dict geometry is translated only.
5. **Validation is unchanged.** A mapping `orientation` that is not three
   finite numbers already fails the mate with a `mate_failed` warning naming
   `mate of '<label>' target orientation` (ADR 0072).

## Options considered

- **Reject a mapping frame with a rotation on a real shape.** This is what
  ADR 0081 does for a mapping *placement* on a shape. Rejected here: the
  mapping form of a frame is documented for real shapes, it maps onto
  `Location` exactly, and applying it costs one constructor argument.
- **Stop recording the orientation.** The record would match the geometry,
  and the author's stated rotation would vanish without a trace. Rejected.

## Success criteria

- A real child mated through a mapping frame with an orientation gets the
  same `placement`, `bbox`, and `mate` record (`origin`, `axis`,
  `joint_world`) as the same mate written with `Location` frames, for a
  rotated anchor, a rotated target, and a revolute mate.
- A mapping frame with no orientation or a zero one, and a sequence frame,
  give the record they gave before.
- A rotated mapping frame on a dict child still gives `mate_failed`.

## Failure criteria

- Any change in a mate whose frames are `Location`s, sequences, or joints.
- A record whose `mate.anchor` or `mate.target` orientation differs from the
  rotation applied.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_mate_frame_mapping_orientation.py` adds 13 kernel
  tests. Against the code before the change 7 failed: the five frames with
  an orientation (anchor and target, single-axis and three-axis), the
  hand-checked 90 degree arm, and the revolute mate. The 6 that passed pin
  what must not change: a mapping with no orientation or a zero one, a list,
  a tuple, a rotated mapping on a dict child (`mate_failed`), and a
  two-component orientation (`mate_failed`).
- **What the user sees.** The motivating mate now records the arm's
  bounding box from `[7, 0, 10]` to `[13, 30, 14]` and
  `placement.orientation` `[0, 0, 90]`; before, the box was the unrotated
  `[10, -3, 10]` to `[40, 3, 14]` beside a recorded target orientation of
  `[0, 0, 90]`. A revolute mate about a target turned 90 degrees about X
  exports the axis `[0, -1, 0]`, as the `Location` spelling does.
- **Agreement with `Location`.** For each of the five rotated frames the
  placement, bounding box, and whole `mate` record equal those of the same
  mate written with `Location` frames to 1e-9.
- **Existing tests.** No assertion changed. The 36 kernel tests of
  placements, mates, joints, dict geometry, and vector validation pass.
- **Files outside `placement.py`.** `registry.py` (the `mate()` docstring
  only).
