# ADR 0087 — A placement moves a dict publication's center of mass

- **Status:** accepted
- **Date:** 2026-12-03
- **Source:** LOG.md, 2026-12-02, "The 16 follow-up findings implemented
  (ADRs 0083–0085)", finding 2; ADR 0085, "Left open"

## Motivation

A publication whose object is a plain dict of geometry facts (the
kernel-free path of ADR 0014) is placed by translating its bounding box.
`normalize.normalize_published` copies every other key as written, so
`mass_properties.center_of_mass` stays where the author wrote it. A `cadx
run` of

```python
publish("arm", {"bbox": {"min": [0, 0, 0], "max": [40, 10, 4]},
                "mass_properties": {"volume": 1600.0, "center_of_mass": [20, 5, 2]}},
        placement=[100, 0, 0])
```

records `bbox` from `[100, 0, 0]` to `[140, 10, 4]` and `center_of_mass`
`[20, 5, 2]`, 80 mm outside the box. The assembly center of mass
(`inspector._assembly_center_of_mass`) weights that point, so a
`center_of_mass` or `stability` check on a placed or mated dict part judges
a mass that is not where the part is. A real shape with the same placement
reports its center of mass in the placed frame (ADR 0015). A dict child
placed by a mate has the same defect: the mate resolves to a position, the
box moves, the center of mass does not.

ADR 0085 found this, and left it open because its own criterion required
that a run with no rotation keep its artifacts bit for bit.

## Decision

1. **The center of mass moves with the box.** When a dict publication has a
   placement, `normalize_published` adds the placement position to
   `mass_properties.center_of_mass`, as it does to `bbox.min` and
   `bbox.max`. The author's dict is not mutated; the record gets a copy of
   `mass_properties` with the moved point. The result is a list of floats,
   as the moved `bbox` corners are.
2. **The inertia tensor is copied.** `matrix_of_inertia` is taken about the
   part centroid (ADR 0037), so a translation does not change it. Rotation
   stays an error (ADR 0085).
3. **Validation.** A `center_of_mass` that is to be moved must be three
   finite numbers. Otherwise the run fails with a `ValueError` starting
   `object '<label>' mass_properties.center_of_mass`, as a malformed `bbox`
   corner does (ADR 0072). `None`, an absent key, and a `mass_properties`
   that is not a mapping are left as written: there is nothing to move.
4. **No placement, no change.** A dict publication with no placement and no
   resolved mate is not read here at all, so its record is identical to
   before, an integer center of mass included.
5. **Other keys.** A dict is open: every key the author writes is copied to
   `spatial.json`. The harness moves the two positional facts it reads
   itself, the bounding box and the center of mass. A positional fact under
   a key of the author's own is still copied as written.

This reverses ADR 0085 decision 5 for `center_of_mass` only: a dict run with
a translation and no rotation now records a different center of mass.

## Options considered

- **Leave it and document it.** The README already says the other keys are
  copied as written. Rejected: the assembly aggregate and two check types
  read the point as a world position, and no author can use the placement
  form without also knowing to pre-translate one key and not the other.
- **Record the authored point under a second key**
  (`center_of_mass_local`, by analogy with `bbox_local`, ADR 0049). No
  reader needs it, and a real shape records no such key. Not added.
- **Rotate dict geometry now that the center of mass moves** (ADR 0085
  option (a)). A separate decision with its own cost (a second Euler
  implementation without the kernel); not part of this finding.

## Success criteria

- The run above records `center_of_mass` `[120.0, 5.0, 2.0]`, and the
  assembly center of mass in `spatial.json` is that point.
- A dict child placed by a synthetic mate records its center of mass moved
  by the resolved position.
- A dict publication with no placement records the same bytes as before.
- A two-component or non-finite `center_of_mass` on a placed dict fails the
  run with a `ValueError` naming the part and the field.
- `matrix_of_inertia`, `volume`, and every other key of a placed dict are
  unchanged, and the author's dict is not mutated.

## Failure criteria

- Any change in the record of a real shape.
- Any change in the record of a dict publication that has no placement.
- A placed dict whose `bbox` and `center_of_mass` disagree by the placement
  position.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_dict_center_of_mass.py` adds 21 tests, none of
  which needs the kernel. Against the code before the change 15 failed. The
  6 that passed pin what must not change: a dict with no placement (an
  integer center of mass stays an integer), and a placed dict with no
  center of mass, a `null` one, no `mass_properties`, or a `mass_properties`
  that is not a mapping.
- **What the user sees.** The motivating run records `center_of_mass`
  `[120.0, 5.0, 2.0]`. A run of a dict base placed at `[100, 0, 0]` and a
  dict arm mated 10 mm above it records the arm's center of mass at
  `[105.0, 5.0, 15.0]` and the assembly's at `[105.0, 5.0, 10.0]`; before,
  both parts and the assembly reported `[5, 5, 5]`.
- **Existing tests.** One literal changed, as the supersession of ADR 0085
  decision 5 requires: the zero-orientation record pinned in
  `tests/test_dict_geometry_orientation.py` now has the moved center of
  mass, and that test is renamed to say so. Fast suite: 1810 passed, 26
  skipped. The 22 kernel tests of dict geometry, placement, and mates pass
  unchanged, so no real shape's record changed.
- **Files outside `normalize.py`.** None in `src/`.
- **Behavior to know.** A dict design that worked around the defect by
  writing its center of mass already in assembly coordinates is now moved
  twice. A placement of `[0, 0, 0]` turns an integer center of mass into
  floats, as it already does for the `bbox` corners.
