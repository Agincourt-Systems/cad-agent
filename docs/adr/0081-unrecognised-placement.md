# ADR 0081 — An uninterpretable placement fails the run

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, "The 16 follow-up proposals implemented
  (ADRs 0069–0077)", proposal 7 (C7)

## Motivation

`publish(label, obj, placement=...)` (ADR 0014) moves a part into the
assembly frame. Two paths leave the part at its authored position while the
run reports success:

1. `placement.placement_position` returns `None` for a value it does not
   recognise: an `int`, a string, a numpy array, a mapping without
   `position`, an unrelated object. `None` also means "no placement", so
   `placement=5` or `placement={"pos": [0, 0, 10]}` leaves the part at the
   origin with an identity placement record, and every clearance,
   interference, and alignment check judges a different assembly from the
   one the author wrote. A mapping with a recognised `position` and an
   unknown key, such as `{"position": [...], "rotation": [...]}` where
   `orientation` was meant, drops the unknown key the same way.
2. `placement.placed_object` wraps `obj.located(placement)` in
   `except Exception: return obj`. When `located` raises, the shape stays
   unplaced while `placement_record` writes the requested position to
   `spatial.json`, so the facts and the geometry disagree. With build123d
   0.10 this happens for a real shape given a list, tuple, or mapping
   placement (`'list' object has no attribute 'wrapped'`) and for an object
   that has a `position` but is not a `Location`, such as an `Axis`.
   `placed_object` also returns the shape unchanged when the object has no
   `located` method at all.

The `except Exception` came with ADR 0014 (commit 5442c80) without a stated
reason. One case it covers is real: an empty build123d shape (`Part()`,
`Compound()`) raises `ValueError("Cannot locate an empty shape")`, and a run
that publishes an empty part with a placement succeeds today with a zero
bounding box and the requested placement record. An empty shape is the same
shape at every position, so for it the unchanged return is correct.

## Decision

1. **Accepted forms are unchanged.** A placement is one of:
   - a build123d `Location` (including `Pos` and `Rot`), recognised as
     before by a `position` attribute;
   - a mapping `{"position": [x, y, z], "orientation": [rx, ry, rz]}`, with
     `orientation` optional;
   - a list or tuple `[x, y, z]`.

   No form is added. A numpy array, a build123d `Vector`, or a mapping type
   other than `dict` was ignored before and is now an error; accepting them
   would be a new interface.
2. **An unrecognised placement is a `ValueError`.**
   `placement_position(placement, name)` raises for any value that is not
   `None` and not an accepted form. The message starts with `name` (for a
   part, `object 'arm' placement`, the ADR 0072 style), shows the value,
   and lists the accepted forms. `None` still returns `None`.
3. **A placement mapping has a closed key set.** The keys must be a subset
   of `position` and `orientation`, and `position` is required. An unknown
   key is named in the error with a suggestion: a fixed table maps the
   common synonyms (`rotation`, `rot`, `angles`, `euler` to `orientation`;
   `pos`, `translation`, `offset`, `location`, `xyz` to `position`), and
   `difflib` (cutoff 0.8) suggests the nearest key for a typo such as
   `positon`. `difflib` alone maps `translation` and `location` to
   `orientation`, which is why the table exists.
4. **A placement that cannot be applied is a `ValueError`.**
   `placed_object(entry)` for a non-dict object with a placement:
   - validates the placement with `placement_position` (decision 2), so an
     `int` gets the accepted-forms message rather than a kernel error;
   - returns an empty shape unchanged, tested explicitly with build123d's
     `is_null` property (the case the old `except` protected);
   - rejects a list, tuple, or mapping placement on a real shape before
     calling `located`, with a message saying that a shape is placed by a
     `Location` such as `Pos(x, y, z)` and that the sequence and mapping
     forms place synthetic dict publications only;
   - rejects an object with no callable `located` (for example a
     `BuildPart` builder published instead of its `.part`);
   - re-raises any exception from `located` as a `ValueError` naming the
     part, the placement, and the original exception, chained with
     `from`.
5. **Where it runs.** In the worker, through `normalize_published`, exactly
   where ADR 0072 rejects `placement=[1, 2]`. `normalize_published` calls
   `placement_position` (dict geometry) or `placed_object` (real shapes)
   once per part, after mate resolution and before any export. The run
   fails the way every design error does: `status: "error"`, exit 1, and a
   `ValueError` in `diagnostics.json` `errors` that names the part. The
   export calls to `placed_object` repeat the validation, which is cheap and
   cannot fail once normalisation passed. `registry.py` is not changed.
6. **Dict geometry.** `placed_object` still returns a dict publication
   unchanged. Its placement goes through the same parser (decisions 2 and
   3), so `placement=5` on a dict fails the same way. Its bounding box is
   translated by the position only; an `orientation` is recorded and not
   applied, as ADR 0014 decided. That mismatch is out of scope here.
   (Superseded by ADR 0085: a non-zero orientation on dict geometry fails.)
7. **Mates.** `_location_from` and the synthetic mate arithmetic call the
   same parser, so an unrecognised mate frame (for example `anchor=5`)
   now raises with the frame's name (`mate of 'arm' anchor ...`) instead
   of `cannot interpret 5 as a mate frame`. `resolve_mates` turns it into a
   `mate_failed` warning, as ADR 0024 and ADR 0072 decided; mates need no
   other change. A placement that a mate computes is always a `Location`
   (real shapes) or a 3-list (dict geometry), so it always passes.

## Options considered

- **Validate in `registry.publish`.** Gives a traceback that points at the
  design line. Rejected for the reason ADR 0072 gave: it would be a second
  validation site beside normalisation, and the `located` failure can only
  be found by calling `located` on the real shape, which normalisation
  already does. The worker error already names the part.
- **Convert a sequence or mapping placement to a `Location` for real
  shapes.** `_location_from` already does this for mate frames. Rejected:
  it adds an accepted form for real shapes (an interface change with its own
  orientation-convention question), and the fix in the design is one word
  (`Pos(...)`).
- **Keep `except Exception` and emit a warning.** The run would still
  report checks on the wrong assembly. Rejected.
- **Accept unknown mapping keys silently, or warn.** An ignored `rotation`
  is the silent failure this ADR removes. Rejected.
- **Accept `{"orientation": ...}` without `position` as a pure rotation.**
  Dict geometry does not apply orientation (decision 6), and a real shape
  never takes a mapping, so the form would have no effect anywhere.
  Rejected.

## Success criteria

- `cadx run` of a dict publication with `placement=5`,
  `placement="up"`, `placement={"pos": [0, 0, 10]}`,
  `placement={"orientation": [0, 0, 0]}`, or
  `placement={"position": [0, 0, 10], "rotation": [0, 0, 90]}` exits 1 with
  a `ValueError` in `diagnostics.json` that names `object 'arm' placement`
  and shows the value; the unknown-key cases suggest the meant key.
- A build123d part with `placement=5` and one with `placement=[0, 0, 10]`
  fail the run with a named error; one with `placement=Axis.Z` (a `located`
  failure) fails naming the part and the original exception.
- An empty build123d part with a `Location` placement still runs.
- An unrecognised mate frame gives a `mate_failed` warning naming the
  frame.
- Every existing placement, mate, and assembly test passes, except the one
  assertion that pinned `placement_position({"orientation": [...]}) is
  None`, which decision 3 reverses.

## Failure criteria

- A design with a valid placement (a `Location`, a `{"position": ...}`
  mapping, or a 3-sequence on dict geometry) produces different artifacts.
- A placement that is given and not applied still lets the run succeed.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_placement_interpretation.py` adds 34 tests: 30
  kernel-free (`placement_position` forms and keys, `placed_object` with
  stand-in shapes, `cadx run` of dict publications, an unrecognised mate
  frame) and 4 kernel (`Box` with `placement=5`, `[0, 0, 10]`, and
  `Axis.Z`; an empty `Part()` with a `Location`). Against the code before
  the change, 30 failed. The 4 that passed pin unchanged behavior: the
  accepted forms, a valid placement applied through `located`, no placement
  and dict geometry returned unchanged, and the empty real part that runs.
- **What the user sees.** A dict or real part with an uninterpretable
  placement fails `cadx run` with exit 1, empty stderr, and one `ValueError`
  in `diagnostics.json` starting `object 'arm' placement`; `{"pos": ...}`
  and `{"position": ..., "rotation": ...}` suggest `position` and
  `orientation`. `placement=Axis.Z` on a `Box` reports
  `could not be applied to the Box (TypeError: ...)`. `anchor=5` gives a
  `mate_failed` warning starting `mate of 'arm' anchor 5 is not a
  placement`.
- **Existing tests.** One assertion changed, as decision 3 requires:
  `tests/test_vector_validation.py::test_placement_position_accepts_every_valid_form`
  no longer asserts `placement_position({"orientation": [0, 0, 0]}) is
  None`. Fast suite: 749 passed, 22 skipped. Kernel run of every
  `test_assembl*`, `test_mate*`, `test_placement*`, `test_vector_validation`,
  and every file that contains `placement=` (20 files): 192 passed.
  `ruff check src tests` and `python3 -m mypy` clean.
- **Files outside `placement.py`.** None in `src/`: normalisation already
  called the two functions once per part, so `registry.py`,
  `normalize.py`, and `exports.py` are unchanged.
