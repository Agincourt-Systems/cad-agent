# ADR 0065 — Richer run comparison

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-11-24 full code review, proposal 13

## Motivation

`cadx compare LEFT RIGHT` is how an agent checks whether an edit changed the
geometry it meant to change. `compare.compare_runs` reports only the
bounding-box size delta of each object present in both runs. An agent cannot
see that a part appeared or disappeared, that a part moved without changing
size, that its volume or mass changed, that a hole was added, or that a check
went from pass to fail. Two runs that differ in all of these can compare as
`bbox.size: [0, 0, 0]`.

A run directory without `spatial.json` (for example a failed run, or the
wrong path) makes `read_json` raise `FileNotFoundError`. The CLI's top-level
handler turns that into `{"status": "error", "message": "[Errno 2] ..."}` but
also prints a traceback on stderr, and the message does not say what to do.

## Decision

1. **Existing output unchanged.** `status`, `left`, `right`, and
   `changes.objects[<id>]["bbox.size"]` keep their keys and values, so current
   consumers do not break. `changes.objects` still holds every object present
   in both runs.
2. **Objects added and removed.** `changes.objects_added` and
   `changes.objects_removed` list object ids present only in the right or
   only in the left run, sorted.
3. **More per-object deltas.** For an object in both runs,
   `changes.objects[<id>]` also carries `right - left` for each of these
   metrics, only when the field exists on both sides: `bbox.min`, `bbox.max`,
   `bbox.center` (midpoint of min and max), `mass_properties.volume`,
   `mass_properties.area`, `mass_properties.mass`,
   `mass_properties.center_of_mass`, `placement.position`,
   `placement.orientation`, and `topology.solids`, `.faces`, `.edges`,
   `.vertices`. A metric present on exactly one side is listed in
   `changes.objects[<id>]["one_sided"]` (key omitted when empty), so a mass
   that appears when a material is assigned is visible and counts as a change.
4. **Features.** `changes.features` holds `added` and `removed` (feature ids,
   sorted) and `changed`: for each feature id in both runs whose record
   differs, `{<field>: {"left": value, "right": value}}` for every differing
   field. A field present on one side only is reported with `null` on the
   other. Numbers compare within the tolerance in point 6, recursively through
   lists and dicts. Feature records without an `id` cannot be paired and are
   ignored.
5. **Checks.** When both runs have `checks.json`, `changes.checks` holds
   `changed` (`{<check id>: {"left": status, "right": status}}` for each check
   whose status differs) and `added` and `removed` (check ids present on one
   side only). When either run lacks `checks.json`, `changes.checks` is `null`
   and `summary.checks_compared` is `false`.
6. **Summary.** `summary` holds `identical` (bool), `tolerance`
   (`{"relative": 1e-6, "absolute": 1e-6}`: two numbers are equal when
   `|a - b| <= max(1e-6 * max(|a|, |b|), 1e-6)`, the rule of Python's
   `math.isclose`), `checks_compared`, and `counts` with `objects_added`,
   `objects_removed`, `objects_changed`, `features_added`,
   `features_removed`, `features_changed`, `checks_changed`, `checks_added`,
   and `checks_removed`. An object counts as changed when any compared metric
   differs beyond the tolerance or any metric is one-sided. `identical` is
   true exactly when every count is zero.
7. **Missing `spatial.json`.** `compare_runs` raises `ValueError` naming the
   run directory and telling the caller to run `cadx run` or `cadx inspect`
   first. The `compare` branch of `cli._dispatch` catches `ValueError` and
   prints `{"status": "error", "message": ...}` with exit code 2 and no
   traceback, the same pattern as `shots`. This is a five-line edit to
   `cli.py`, which another track owns.

## Options considered

- **Report only fields that changed.** Rejected for the per-object deltas:
  the existing `bbox.size` is always reported, even as `[0, 0, 0]`, and a
  consumer reading `changes.objects[id]["bbox.min"]` should find it whenever
  both runs have it. The summary gives the changed/unchanged answer.
  Feature records are reported only when changed, because a run has dozens of
  detected planar datums and listing each unchanged one is noise.
- **Include `matrix_of_inertia` and the link-frame tensors.** Deferred: a
  3x3 delta per tensor doubles the object record, and the tensors follow from
  volume, bounding box, and centre of mass for the common cases. A consumer
  that needs them can read both `spatial.json` files.
- **Compare non-numeric object fields (role, material, metadata).** Deferred
  for objects; features compare every field because their records are small
  and their fields are the facts the checks read.
- **Match features by geometry instead of id.** Rejected for now: detected
  feature ids are assigned in detection order, so an edit that adds a face
  can renumber `feat.auto_*` ids and show as added plus removed. Geometric
  matching is a larger design; the README states the limitation.
- **Leave the missing-file error to the top-level handler.** Rejected: it
  prints a traceback on stderr and a message that does not say what to do.

## Success criteria

- The existing CLI compare assertions (`tests/test_cli_contract.py`,
  `tests/test_end_to_end_agent_loop.py`) pass unchanged.
- Kernel-free tests on hand-built `spatial.json` files show: added and
  removed objects; each per-object metric delta; `one_sided` metrics;
  feature added, removed, and changed with field names; check status changes
  with old and new status; `checks: null` when a `checks.json` is missing;
  `identical` true for equal runs, true within tolerance, and false otherwise,
  with correct counts.
- One test through the real CLI compares two real runs and reads the new keys.
- `cadx compare` on a directory without `spatial.json` exits nonzero, prints a
  JSON error naming the directory and `spatial.json`, and prints nothing on
  stderr.

## Failure criteria

- Any change to `status`, `left`, `right`, or `bbox.size` values for inputs
  that worked before.
- `identical` true for two runs whose object set, feature set, metric values,
  or check statuses differ beyond the tolerance.

## After Action Report

All success criteria are met. `tests/test_compare_runs.py` adds 17 tests (15
kernel-free, 2 through the CLI); all 17 failed before the change (16 on the
missing keys, the CLI error test on the traceback and `[Errno 2]` message)
and pass after it in about 8 s.

- **Compatibility.** The existing compare assertions in
  `tests/test_cli_contract.py` and `tests/test_end_to_end_agent_loop.py`
  pass unchanged. The one behavioral difference for old inputs is that an
  object without a `bbox` no longer raises `KeyError`; its other metrics are
  compared and `bbox.size` is omitted.
- **Real runs.** Comparing two real runs where a second part was added and a
  published hole moved 2 mm reports `objects_added: ["obj.tab"]`, the hole's
  `center` change, `checks: null`, and `identical: false`. The added part's
  detected planar datums appear in `features.added`, which is correct but
  noisy; geometric feature matching remains the deferred option above.
- **Error path.** A run directory without `spatial.json` now exits 2 with a
  message naming the directory and the command to run, and stderr is empty.
- **Outside the file list.** `src/cadx/cli.py` gained the five-line
  `ValueError` guard on the `compare` branch.
