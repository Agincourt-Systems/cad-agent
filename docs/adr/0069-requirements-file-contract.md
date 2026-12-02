# ADR 0069 — Requirements file contract

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-12-01, "Found by the agents, out of scope, not
  fixed", proposal 1

## Motivation

`evaluate.evaluate_run` and `evaluate.sweep_run` read the requirements file
with `yaml.safe_load(path.read_text()) or {}` and evaluate
`requirements.get("checks") or []`. Four inputs reach a wrong result:

- A missing file raises `FileNotFoundError`. `cadx evaluate` prints a JSON
  error but also a Python traceback, the path of an unexpected bug.
- An empty file, a file without `checks`, `checks:` (null), or `checks: []`
  evaluates zero checks and reports `pass` with exit 0. `cadx loop` stops on
  that `pass` after its first iteration. A gate that checked nothing reports
  success.
- A top-level key is never looked at, so `check:` (a typo of `checks`) is a
  file with zero checks and passes.
- A file that is a YAML list or scalar raises `AttributeError` on `.get`.

`cadx sweep` has the same defects, and also reports `pass` for a file whose
checks contain no `parametric` check: it ran nothing.

ADR 0060 validates each check against `_CHECK_SCHEMAS`, and ADR 0061 made a
bad params file a named error. The requirements file itself has neither.

## Decision

1. **One loader.** `files.load_requirements(path)` reads the file and raises
   `files.RequirementsFileError` (a `ValueError`, modeled on ADR 0061's
   `ParamsFileError`) when the file does not exist, does not parse as YAML,
   is empty, or is not a mapping. Every message names the path and the
   problem. There is no optional default: `evaluate` and `sweep` have nothing
   to do without a requirements file, so the default `requirements.yaml`
   must exist too.
2. **Top-level key table.** `evaluate._REQUIREMENTS_SCHEMA`, next to
   `_CHECK_SCHEMAS` and built from the same `_Schema` class, lists the
   allowed top-level keys:
   - `checks` (list or null): the only key the evaluator reads.
   - `units` (`mm` only): written by the `cadx init` starter and by 63 of
     the 87 requirements files in the tests, README, and docs, always as
     `mm`. The evaluator does not convert units; every
     comparison is in millimeters. A file that states `units: in` would have
     its inch values compared against millimeter geometry without warning,
     so any value other than `mm` is an error. This rule is derived from that
     hazard: the alternative is a gate that silently checks the wrong
     numbers.
   - `intent` and `assumptions` (any value, not interpreted): the design
     specification (`docs/specs/agentic-cad-harness-spec.md`, "Requirement
     Schema") documents them as part of the file format, and its "Minimal
     Human Input Policy" asks agents to write assumptions there.
   - `description` and `note` (any value): the free-text annotations every
     `_Schema` accepts (ADR 0060 decision 6).
   An unknown key fails with a message that names it, suggests the closest
   allowed key, and lists the allowed keys (the ADR 0060 wording, reused
   through `_schema_problems`). `checks` that is not a list is an error.
3. **Zero checks is an error, never a pass.** A file whose `checks` is
   missing, null, or an empty list raises `RequirementsFileError` ("defines
   no checks"). This holds for `cadx evaluate` and `cadx sweep` alike, and
   for an empty file (decision 1).
4. **`cadx sweep` with no `parametric` check is an error.** Today it reports
   `{"status": "pass", "sweeps": []}` and exit 0. It now raises
   `RequirementsFileError` ("defines no parametric checks"). `sweep` exists
   only to run sweeps; a file without one gives it nothing to check, and the
   principle is that a gate does not report success when it checked nothing.
   A script that runs `sweep` on every project, sweeps or not, now sees exit
   1 on a project without sweeps; it should run `evaluate`, which runs the
   parametric checks too.
5. **All problems at once.** Unknown keys, a wrong `units`, a non-list
   `checks`, and zero checks are reported together in one message, so an
   agent fixes the file in one edit.
6. **Validation happens before any write.** `evaluate_run` raises before it
   writes `checks.json` or `report.md`; `sweep_run` raises before any sweep
   directory is touched. A `checks.json` left by an earlier evaluation of the
   same run directory stays as it was.
   *Superseded in part by ADR 0078: `evaluate_run` deletes an earlier
   `checks.json` and `report.md` first, so a failed evaluation leaves no
   result that reads as current.*
7. **CLI.** The `evaluate` and `sweep` handlers in `cli._dispatch` catch
   `RequirementsFileError` and print `{"status": "error", "message": ...}`,
   exit 1, with no traceback (the ADR 0061 convention).
8. **In-process callers.** `evaluate_run` and `sweep_run` raise the error;
   `loop.loop_until_done` does not catch it (this ADR does not edit
   `loop.py`). `cadx loop` therefore stops at the first evaluation with
   `cli.main`'s generic handler: a JSON error with exit 1, plus a traceback
   on stderr. See the After Action Report for what that leaves behind.
9. **Per-check validation is unchanged** (ADR 0060). A file with at least one
   valid check evaluates exactly as before.

### Requirements files with zero checks in the repository

Before decision 3, `tests/`, `README.md`, `docs/`, and the `cadx init`
starter were searched for requirements files that define no checks: YAML and
JSON strings written as a requirements file, the `evaluate_run` and
`sweep_run` test helpers, and the README and specification examples. None
was found. Every requirements file in the repository has at least one check
and uses only `units` and `checks` at the top level, except the
specification example, which adds `intent` and `assumptions` (decision 2).
The `parametric` checks with `checks: []` in
`tests/test_requirements_validation.py` and `tests/test_evaluator_robustness.py`
are per-check entries (ADR 0060), not top-level, and are unchanged.

## Options considered

- **Validate top-level keys inside `files.load_requirements`.** Rejected: the
  allowed set is a fact about the evaluator, and ADR 0060 put the key tables
  in `evaluate.py`; two tables would drift.
- **A missing default `requirements.yaml` means "no checks" (the ADR 0061
  params rule).** Rejected: no parameters is a valid run, but no checks is a
  gate that checks nothing.
- **Allow any `units` value and ignore it.** Rejected for the hazard in
  decision 2. Converting units is a feature, not a validation rule, and is
  out of scope.
- **Reject `intent` and `assumptions`.** Rejected: the specification
  documents them, and the policy asks agents to record assumptions there.
- **Make `cadx sweep` with no parametric check a `pass` with a warning.**
  Rejected: exit 0 is read as success by shells and agents; a warning in a
  passing payload is not.
- **Subclass `ParamsFileError` so `cli.main`'s existing handler catches the
  new error everywhere, `loop` included.** Rejected: a requirements file is
  not a params file, and a caller that catches `ParamsFileError` to report a
  params problem would misreport it. Whether `cadx loop` should report the
  error without a traceback is left to a follow-up that may edit `loop.py`
  or `cli.main`.

## Success and failure criteria

Success:

- `cadx evaluate` and `cadx sweep` with a missing, unparsable, empty,
  non-mapping, or zero-check requirements file exit 1 with a JSON error
  naming the path and the problem and no traceback; `evaluate_run` writes no
  `checks.json`.
- An unknown top-level key fails with its name, a suggestion, and the
  allowed keys; `units: in` and `checks` that is not a list fail.
- `intent`, `assumptions`, `description`, `note`, and `units: mm` are
  accepted.
- `cadx sweep` with no parametric check exits 1.
- `evaluate_run` raises a `ValueError` subclass; the behavior of `cadx loop`
  on a missing or empty file is measured and reported.
- The listed test files and the fast suite pass; ruff and mypy are clean.

Failure:

- A requirements file with at least one valid check changes its result.
- Any existing test assertion has to change other than one that expected a
  zero-check `pass`.

## After Action Report

Red: `tests/test_requirements_file_contract.py` has 41 tests. With
`RequirementsFileError` and a `load_requirements` that kept the old
`yaml.safe_load(...) or {}` behavior, 35 of the first 39 failed; the 4 that
passed pin behavior that must not change (the loader returns a mapping, the
documented keys are accepted and change nothing, a valid `evaluate` passes,
a valid `sweep` runs). The 2 unreadable-file cases (a directory, bytes that
are not UTF-8) were added with the implementation; against the stub they
raise `IsADirectoryError` and `UnicodeDecodeError`, not the named error.

Against the success criteria:

- Missing, unparsable, empty, comment-only, list, scalar, and zero-check
  files raise `RequirementsFileError` from both `evaluate_run` and
  `sweep_run`, with the path in the message; no `checks.json`, `report.md`,
  or `sweeps/` is written. Through `cli.main`, `evaluate` and `sweep` exit 1
  with a JSON error and an empty stderr. Met.
- `check:` reports `unknown key 'check' (did you mean 'checks'?)`, the
  allowed keys, and "defines no checks" in one message; `units: in` and a
  mapping-valued `checks` fail. Met.
- `intent`, `assumptions`, `description`, `note`, and `units: mm` give the
  same result as a file with `checks` only. Met.
- `cadx sweep` on a file with only non-parametric checks exits 1. Met.
- `cadx loop` (measured with `--max-iterations 2 --agent-command true`):
  - missing file: before, exit 1 with a `FileNotFoundError` message and a
    traceback; now exit 1 with `requirements file not found:
    requirements.yaml` and a traceback on stderr (`cli.main`'s generic
    handler).
  - empty file: before, exit 0 with `status: pass`, `reason:
    checks_passed` after one iteration; now exit 1 with the "is empty; it
    defines no checks" error and a traceback.
  - In both cases run `0001` has been created and rendered, the agent
    command never runs, and `artifacts/loop.json` is not written (the loop
    raises before `_finish`). A follow-up that may edit `loop.py` or
    `cli.main` could load the requirements file before the first run and
    report the error without a traceback.
- Gates: the listed files plus `test_parametric.py`, `test_cli_contract.py`,
  and `test_loop_orchestration.py` (292 tests, kernel tests included) pass;
  fast suite 553 passed; `ruff check src tests` and `python3 -m mypy` clean.
  Met.

Failure criteria: none triggered. No requirements file in the repository
defines zero checks or a top-level key outside the table, and no existing
test assertion changed.

### Addendum (coordinator, at merge): the loop checks the file up front

The follow-up named above is done on `claude/adr-0069-loop-requirements-preflight`.
`evaluate.load_checks` is public (it was `_load_checks`). `loop.loop_until_done`
calls `runner.check_design_file` and then `load_checks` before the first run,
and `cli.main` reports `RequirementsFileError` the way it reports
`ParamsFileError`. `cadx loop` with a requirements file that is missing,
empty, check-free, not a mapping, unparsable, or has an unknown top-level key
now exits 1 with the named JSON error, nothing on stderr, no run directory,
and no `loop.json` (`tests/test_loop_requirements_preflight.py`, 7 tests, 6
failed first). The design is checked first so a missing design stays the
error reported when both files are missing. The handler-level `try` in the
`evaluate` and `sweep` commands was removed because `cli.main` covers it.

Merging this ADR with ADR 0074 changed two assertions in
`tests/test_loop_input_failure.py`: the error type of a requirements file
deleted in mid-loop is `RequirementsFileError`, not `FileNotFoundError`, and
a missing requirements file on iteration 1 raises `RequirementsFileError`
with no run directory. `tests/test_graceful_evaluation.py::test_loop_forwards_timeout_to_evaluate`
stubs every loop stage, so it now writes the two input files the preflight
reads.
