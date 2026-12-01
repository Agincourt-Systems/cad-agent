# ADR 0058 — Parametric sets overlay the run's parameters

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 code review, proposal 2

## Motivation

A `parametric` check (ADR 0020) re-runs the run's `source_snapshot.py` once per
parameter set. Each set is written as the whole parameter file of its re-run,
so it replaces the parameters the run was executed with. A run executed with
`tilt: 30` and swept with the set `{unrelated: 1}` evaluates at the design's
default `tilt`: the plate's bounding-box z is 4.0, not 13.46 (reproduced in the
review). A stack-up study varies one or two parameters and expects every other
parameter to stay where the run put it. ADR 0020 does not say which behavior is
intended, and the replacing behavior silently evaluates a different design.

## Decision

1. **Overlay.** A set's parameters overlay the run's parameters: the parameters
   of set *i* are `{**run_params, **set_i}`. A parameter the set does not name
   keeps the run's value. The overlay is shallow: a set that names a key whose
   value is a mapping replaces that whole value.
2. **Source of the run's parameters.** The run directory's
   `params.resolved.yaml` is the record. `runner.run_design` has written it
   since ADR 0001, and the worker reads the design's `params` from it, so it is
   exactly what the run executed with. No change to `runner.py` is needed.
3. **One code path.** The overlay happens in `evaluate._run_param_set`, which
   both `cadx evaluate` (`_check_parametric`) and `cadx sweep` (`sweep_run`)
   reach, so the two commands cannot disagree.
4. **Record.** The parametric record gains `base_params`: the run parameters
   the sets were overlaid on. Each set's `params` stays the set exactly as
   written in `requirements.yaml`, so a reader can match a set record to its
   source line. The parameters a set actually ran with are in that set's own
   `sweeps/<id>/NNNN/params.resolved.yaml`.
5. **Run directory without a parameter record.** A run directory that has no
   `params.resolved.yaml`, or whose file is not a mapping (for example a
   hand-built or truncated directory), does not crash the check. Each set then
   runs with its own parameters only (the pre-ADR behavior), `base_params` is
   `null`, and the record carries a `warning` that says so. The set results are
   still judged normally; the warning does not fail the check, because the
   sweep did evaluate what the sets asked for.
6. **Nested sweeps.** A `parametric` sub-check inside a set uses that set's run
   directory as its run, so it overlays on the set's resolved parameters. This
   follows from decision 2 and needs no extra code.

## Options considered

- **Keep replacement and document it.** Rejected: a sweep that names one
  parameter would silently evaluate defaults for all others, which is the
  defect being fixed, and agents would have to copy the run's whole parameter
  file into every set.
- **Opt-in overlay (`inherit: true`).** Rejected: the default would remain the
  surprising behavior. No existing test or example relies on replacement except
  one test that used an empty set `{}` to make a re-run fail (see AAR).
- **Deep merge.** Rejected: parameters in this project are flat scalars in every
  example, and a deep merge makes "replace this list" impossible to express.
- **Record the parameters in `diagnostics.json` instead.** Rejected:
  `diagnostics.json` already carries `params`, but it is written by the worker
  and is absent when the worker dies early; `params.resolved.yaml` is written
  before the worker starts.

## Success and failure criteria

Success:

- A kernel run with `tilt: 30`, swept with `{unrelated: 1}`, reports a
  bounding-box z of 13.46 (not 4.0) through `cadx evaluate`.
- `cadx sweep` gives the same overlaid result.
- A set that names a parameter still overrides the run's value.
- A run directory without `params.resolved.yaml` evaluates with
  `base_params: null` and a `warning`, and does not abort.
- Every other parametric test passes unchanged.

Failure: any parametric test other than the empty-set test needs a changed
assertion; `cadx evaluate` aborts on a run directory without a parameter
record; `runner.py` needs a change.

## After Action Report

All success criteria are met. `tests/test_parametric_overlay.py` adds 5 tests;
all 5 failed before the change (the kernel case observed bbox z 4.0) and pass
after it (13.46). `cadx sweep` gives the same overlaid result because both
commands reach `_run_param_set` through `_check_parametric`. A run directory
with no `params.resolved.yaml`, or one that is not a mapping, reports
`base_params: null` and a `warning`, and its sets run as before.

No `runner.py` change was needed: `params.resolved.yaml` has been written by
every `cadx run` since ADR 0001.

One existing assertion input changed, as the failure criterion allows:
`tests/test_parametric.py::test_parametric_set_run_failure_is_recorded` used
the empty set `{}` to make the design raise on a missing `width`. Under the
overlay that set inherits the run's `width: 40` and passes, so the set is now
`{width: not_a_number}`; the assertions are unchanged. The parametric tests in
`test_kinematic_joints.py`, `test_rom_enforcement.py`,
`test_graceful_evaluation.py`, and `test_evaluator_robustness.py` pass
unchanged.
