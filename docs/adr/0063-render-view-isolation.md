# ADR 0063 — Per-view render isolation

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 full code review, proposal 5 (renderer half)

## Motivation

`cadx render` writes up to eight outputs from one run: four hidden-line SVG
views (`iso`, `top`, `front`, `right`), three SVG sections (`section_xy`,
`section_xz`, `section_yz`), and the shaded raster `shaded_iso.png`, then the
contact sheet. `cadx shots` writes one shaded PNG per requested camera. Today
an exception in any one projection escapes `render_run` or `render_shots`, so
the command prints a JSON error and writes nothing further. The three crashes
fixed on 2026-10-31 (a `ShapeList` section, a camera collinear with its up
vector, a degenerate SVG arc) each aborted the whole render although each
affected one view. The next unknown OCCT or exporter failure will do the same.
An agent that loses every image because one section failed cannot inspect the
seven views that would have rendered.

## Decision

1. **One guard per output.** `renderer._guard_output` runs the producer of one
   output. A failure costs that output only and appends one warning to the
   renderer's existing warning list (the manifest `warnings` array for
   `render`, the payload `warnings` array for `shots`):

   ```json
   {"type": "render_view_failed", "kind": "view|section|raster|shot",
    "view": "<name>", "exception": "<exception class name>",
    "message": "<str(exc)>", "path": "<target that was not written>"}
   ```

   Guards wrap each SVG view (`_write_projection_svg`), each section (the
   `_plane_section` cut and its projection together, since the 2026-10-31
   `TreeError` came from the cut), the `shaded_iso` raster, and each
   `cadx shots` camera. On failure the guard deletes the target file if it
   exists, so neither a partial file nor a stale file from an earlier render
   survives under the name of an output that this render did not produce.
2. **Missing outputs are handled downstream.** A failed output is absent from
   `views`, `sections`, `rasters`, or `shots`, exactly like an output that was
   skipped because it had no geometry. The contact sheet already falls back to
   its placeholder panel when `shaded_iso` is missing, so it needs no change.
   The STEP-import failure (`render_step_failed`) and per-part STL failure
   (`raster_part_failed`) warnings keep their current meaning.
3. **Status rule.** Let *failed* be the number of `render_view_failed`
   warnings and *produced* the number of outputs written by guarded producers
   (views, sections, rasters for `render`; shots for `shots`). The status is
   `"error"` when *failed* > 0 and *produced* = 0, otherwise `"ok"`. A run with
   no exports attempts nothing and stays `"ok"`, as before. The contact sheet
   does not count as produced: it is always drawn from `spatial.json` and
   shows only placeholders when every real view failed.
4. **Payload shape.**
   - `render_run` returns `{"status", "contact_sheet", "manifest", "views",
     "warnings"}`. `warnings` is new and equals the manifest's `warnings`. On
     `"error"` the payload also carries `"message"`, and the manifest's
     `status` field is `"error"`. The contact sheet and manifest are still
     written on error, so the warnings can be read from disk.
   - `render_shots` returns its existing keys; `status` follows the rule
     above, and on `"error"` the payload carries `"message"`.
   - `cadx render` and `cadx shots` exit 0 when `status` is `"ok"` and 1 when
     it is `"error"`. This is a two-line change in `src/cadx/cli.py`.
5. **Scope.** `cadx loop` treating a render failure as a warning (the other
   half of proposal 5) is out of scope here; `loop.py` belongs to another
   track.

## Options considered

- **Guard the whole render once** and return whatever finished. Rejected:
  outputs after the failing one are lost, which is the defect.
- **Fail the command on any guarded failure.** Rejected: an agent then has to
  parse the error to learn that seven of eight outputs exist. A nonzero exit
  is kept for the case where nothing useful was produced.
- **Count the contact sheet as an output.** Rejected: it always exists, so
  `render` could never fail and the exit code would carry no information.
- **Leave a partially written file in place.** Rejected: a file whose view is
  not listed in the manifest misleads an agent that lists `views/`.

## Success criteria

Written so `tests/test_render_view_isolation.py` fails before and passes
after the change:

- One SVG view forced to raise: the other three views and all sections exist,
  one `render_view_failed` warning names the view and exception class, and
  `cadx render` exits 0.
- One section cut forced to raise: the other sections and all views exist,
  with one warning of kind `section`.
- The `shaded_iso` raster forced to raise: the SVG views exist, the contact
  sheet is drawn with a placeholder panel, and the warning has kind `raster`.
- A stale output file from an earlier render is removed when its view fails.
- Every guarded producer forced to raise: `cadx render` exits 1 with
  `status: "error"`, and the manifest is still written.
- One `cadx shots` camera forced to raise: the other shots exist and the
  command exits 0; every camera forced to raise: exit 1.
- The existing render test files pass unchanged.

## Failure criteria

Any change to outputs or payloads of a render in which no producer raises,
other than the added `warnings` key on `render_run`; a guard that swallows a
failure without a warning; an edit to `cli.py` beyond the exit-status lines.

## After Action Report

Every success criterion is met. `tests/test_render_view_isolation.py` has 7
tests: one per guard (view, section, raster, shot), the stale-file removal,
and the two all-fail cases. All 7 failed before the change, because the forced
exception escaped `render_run`/`render_shots` and the CLI's top-level handler
exited 1. All 7 pass after it. The 10 existing render test files (55 tests)
pass unchanged, so a render in which no producer raises keeps its outputs and
payload; the only payload change is the added `warnings` key on `render_run`.

`cli.py` changed in two lines: `render` and `shots` now exit 1 when the
payload status is `"error"`. `cadx loop` stores the `render_run` payload in
its iteration record and does not read its status, so loop behavior is
unchanged; making loop treat a render failure as a warning remains with the
loop track (proposal 5, second half).
