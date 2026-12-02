# ADR 0078 — Evaluation entry contract: unknown types, vacuous checks, stale results

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-12-01, "Found during this work, out of scope, not
  fixed (proposals)", items 3, 4, and 5 (C3, C4, C5)

## Motivation

Three defects remain at the point where a requirements file enters the
evaluator.

- **C4, unknown check `type`.** `evaluate._dispatch_check` raises
  `UnsupportedCheckType` for a `type` it does not route, and
  `_evaluate_check` re-raises it. `cadx evaluate` therefore prints a
  traceback, writes no `checks.json`, and one misspelt type hides the result
  of every other check. Every other malformed entry already fails alone
  (ADRs 0021, 0022, 0060); the unknown type was kept as an abort by ADR 0020
  and ADR 0060 decision 4. A parametric sub-check of unknown type raises from
  the validator the same way.
- **C3, a check that checks nothing.** A `parametric` check with no
  sub-checks (`checks` missing or `[]`) passes every set whose run succeeds.
  ADR 0069 made a requirements file with no checks an error because a gate
  that checks nothing must never report a pass; the same hazard exists
  inside one check.
- **C5, stale `checks.json`.** When `cadx evaluate` stops before writing (a
  requirements-file error, a run directory without `spatial.json`), the
  `checks.json` and `report.md` of an earlier evaluation of the same run
  directory survive and read as the current result. ADR 0069 decision 6
  kept them on purpose; its intent, "nothing written", is better served by
  leaving no result than by leaving an old one.

## Decision

1. **An unknown `type` fails alone.** `requirements.validate_check` reports
   a `type` that is not a key of `_CHECK_SCHEMAS` as an invalid check, so
   `_evaluate_check` returns a `status: "fail"` record and the other checks
   still evaluate. The error names the type, offers the closest known type
   (`difflib`, cutoff 0.6, as for keys), and lists the known types:
   `unknown check type 'dimenson' (did you mean 'dimension'?); known types:
   bend, center_of_mass, ...`. The two specified but unimplemented types say
   so: `check type 'symmetry' is specified but not implemented; known types:
   ...`. A `type` that is not a string (`3`, a list) is reported the same way
   by its `repr`, without a suggestion.
2. **A parametric sub-check of unknown type** is a problem of the parametric
   check (the existing `_item_problems` path), so the parametric check fails
   before it deletes an earlier sweep or runs any set, with an error that
   names the sub-check.
3. **`UnsupportedCheckType` is removed.** Nothing raises it any more. It is
   removed from `cadx.requirements` and from `cadx.evaluate.__all__`. Its
   only users were tests (`tests/test_module_layout.py` imports it through
   `cadx.evaluate`); `loop.py` and `cli.py` never named it. The last line of
   `_dispatch_check` becomes an `AssertionError`, unreachable because
   validation admits only the routed types.
4. **`cadx sweep` and unknown types.** `sweep_run` used to evaluate only
   entries whose `type` is `parametric` and ignore the rest, so a misspelt
   `type: parametrc` was skipped silently whenever the file had another
   sweep. Sweep now skips only entries of a known non-parametric type;
   every other entry (a parametric check, an unknown type, an entry that is
   not a mapping or has no `type`) is evaluated, so an entry that might
   have been a sweep fails instead of disappearing. "defines no parametric
   checks" is still raised when nothing is left to evaluate.
5. **`cadx loop` and unknown types.** No change to `loop.py`. The loop's
   preflight (`load_checks`) judges only the file's top level, so an unknown
   type now reaches `evaluate_run`, which returns a failing evaluation; the
   loop hands that to the agent (`CADX_CHECKS_PATH` names a `checks.json`
   with the error) like any failed check. Before, iteration 1 aborted with a
   traceback and later iterations recorded an `input_error`.
6. **A check that would check nothing is invalid** (C3). Each list-valued
   key whose emptiness, or shortness, makes the check vacuous gets a minimum
   item count in its key table. `_Schema.nonempty` (a tuple of keys) becomes
   `_Schema.min_items` (key to count). Cases examined:

   | Check | Key | Vacuous when | Decision |
   |---|---|---|---|
   | `parametric` | `checks` | missing or `[]`: every set whose run succeeds passes | required, at least 1 |
   | `parametric` | `params` | `[]`: no set runs | already at least 1 (ADR 0060); the aggregate also fails with no sets |
   | `interference` | `between` | `[]` or one object: no pair to measure | when present, at least 2 |
   | `manufacturability` | `rules` | `[]` | already at least 1 (ADR 0060) |
   | `view_cone` | `targets` | `[]` | already at least 1 (ADR 0060) |
   | `view_cone` | `occluders` | `[]` or `null` | not vacuous: the cone test still runs; unchanged |
   | `clearance`, `feature_alignment` | `between`, `features` | — | exactly 2 already |
   | `center_of_mass` | `expected`, `region.min`/`max` | `[]` | not vacuous: indexing fails the check; length checks belong to `mass_checks.py` |
   | `stability` | `support` | `[]` | owned by `mass_checks.py` (another track); unchanged here |

   Vacuity that depends on the run, not the file (an `interference` check
   without `between` on a run with fewer than two objects, a
   `manufacturability` check on a part with no features), lives in the check
   functions, which this ADR does not edit.
7. **A failed evaluation leaves no result file** (C5). `evaluate_run` checks
   that the run directory exists, then deletes `checks.json` and `report.md`
   before it reads anything else. It writes both again only after every
   check has been evaluated. Every path that stops the command before the
   write (a requirements-file error, no `spatial.json`, an unreadable
   `spatial.json`, an interrupt, a failed write of `checks.json`) therefore
   leaves no result to misread. A run directory that does not exist has
   nothing to delete.
8. **`cadx sweep` writes no result file.** Its verdict exists only in the
   stdout payload; `checks.json` belongs to `evaluate` (ADR 0020), and a
   sweep failure says nothing about it, so `sweep` leaves `checks.json`
   alone. The `sweeps/<check id>/` trees are per-set run artifacts, not
   verdicts, and keep their ADR 0060 rule: an invalid check does not delete
   an earlier sweep.

## Options considered

- **Keep the abort for unknown types and only drop the traceback** (a named
  error in `cli.main`). Rejected: one misspelt type still hides every other
  result, which is the defect.
- **Keep `UnsupportedCheckType` as an unused export** for callers outside the
  repository. Rejected: an exception class nothing raises invites `except`
  clauses that never fire, which is how C4 hid. A caller that imports it
  fails loudly at import and finds this ADR.
- **Allow `parametric` with no sub-checks when `fail_on_range_violation` is
  true** (the set then checks joint limits). Rejected: a run whose mates
  declare no range produces no violation, so the check would again pass
  while checking nothing; a range-only sweep can state one sub-check.
- **Write an error-shaped `checks.json`** (`status: "error"`, the message)
  instead of deleting. Rejected: a reader that only looks for `status:
  "pass"` reads it correctly, but `cadx compare` and `cadx publish` read
  `checks.json` as a list of check records and would treat the error file as
  an evaluation with zero checks. No file is unambiguous.
- **Delete the result only on the failure paths** (an `except` around the
  body). Rejected: deleting first covers interrupts and failed writes too,
  with one statement.

## Success and failure criteria

Success:

- A requirements file with an unknown type beside a valid check: `cadx
  evaluate` exits 1 with no traceback, writes `checks.json`, the unknown
  entry fails with the type, a suggestion when one is close, and the known
  types, and the valid check passes. `symmetry` says it is not implemented.
- A parametric sub-check of unknown type fails the parametric check before
  any set runs. `cadx sweep` and `cadx loop` on such files exit 1 with a
  JSON payload and no traceback.
- `parametric` with `checks: []` or without `checks`, and `interference`
  with `between` of fewer than two entries, fail with an error.
- After a requirements-file error, a missing `spatial.json`, or an
  unreadable `spatial.json`, no `checks.json` or `report.md` from an earlier
  evaluation remains. `cadx sweep` leaves `checks.json` alone.
- Fast suite, the kernel test files for `parametric`, `loop`, and graceful
  evaluation, ruff, and mypy pass.

Failure:

- A requirements file whose checks are all of known types and non-vacuous
  changes its result.
- An existing test changes an assertion for a reason other than decisions
  1 to 8.

## After Action Report

Red: `tests/test_evaluation_entry_contract.py` has 30 kernel-free tests.
Against the code before the change, 23 failed for the intended reasons: an
unknown type raised (`cadx evaluate` printed `{"status": "error"}` and no
`checks.json`), the loop stopped with `status: "error"`, `parametric` with
`checks: []` ran its sets, `between: ["obj.left"]` passed, and an earlier
`checks.json` and `report.md` survived every error path. The 7 that passed
pin behavior that must not change: `params: []` already failed, an
`interference` with two or more objects still evaluates, a sweep of only
known non-parametric checks is still a file error, a missing run directory
raises before touching anything, a successful evaluation replaces the old
result, and a sweep error leaves `checks.json` alone.

Against the success criteria:

- Unknown type beside a valid check: `cadx evaluate` exits 1, stderr empty,
  `checks.json` written; the record is `status: "fail"` with `unknown check
  type 'dimenson' (did you mean 'dimension'?); known types: bend, ...,
  view_cone`; `symmetry` and `visual` say "is specified but not
  implemented"; a non-string or unhashable type is reported by `repr`; the
  valid check passes; `report.md` prints the error. Met.
- A parametric sub-check of unknown type fails the parametric check, no
  `sets`, and an earlier sweep directory is untouched. `cadx sweep` exits 1
  with the error in `sweeps[0]` and creates no `sweeps/`; a misspelt
  `type: parametrc` and a non-mapping entry fail in `sweep` while a valid
  `dimension` is skipped. `cadx loop --max-iterations 2` exits 1 with
  `reason: max_iterations` and an empty stderr; the agent's
  `CADX_CHECKS_PATH` names a `checks.json` holding the unknown-type error
  beside the passing check. Met.
- `parametric` with `checks: []`, without `checks`, or with `checks: []` and
  `fail_on_range_violation: true`, and `interference` with `between: []` or
  one object, fail with the error and run nothing. Met.
- A requirements file that is empty of checks, has an unknown key, does not
  parse, or is missing; a run without `spatial.json`; and an unreadable
  `spatial.json` each leave no `checks.json` or `report.md`. `cadx sweep`
  with a file error leaves both. Met.
- Gates: fast suite 777 passed, 22 skipped; `ruff check src tests` and
  `python3 -m mypy` clean. The kernel files `tests/test_parametric*.py`,
  `tests/test_loop*.py`, `tests/test_graceful_evaluation.py`,
  `tests/test_check_expressiveness.py`, `tests/test_rom_enforcement.py`,
  `tests/test_kinematic_joints.py`, `tests/test_end_to_end_agent_loop.py`,
  `tests/test_cli_contract.py`, `tests/test_evaluator_robustness.py`,
  `tests/test_requirements_validation.py`, and `tests/test_module_layout.py`
  run together: 207 passed. `UnsupportedCheckType` now appears only in two
  comments that record its removal. Met.

Failure criteria: none triggered. No requirements file in the repository,
README, or tests uses a `parametric` check without sub-checks or an
`interference` `between` shorter than two, except the one test below. Six
existing tests changed their assertions, each because decision 1, 2, 3, or 6
reverses the behavior they pinned:

- `tests/test_evaluator_robustness.py::test_unknown_check_type_still_raises`
  became `test_unknown_check_type_fails_alone` (decision 1).
- `tests/test_requirements_validation.py::test_unknown_type_still_raises`
  and `::test_parametric_sub_check_of_unknown_type_raises` now assert a
  failing record (decisions 1 and 2).
- `tests/test_parametric.py::test_unknown_check_type_errors` reads the error
  from `checks.json` and asserts an empty stderr (decision 1).
- `tests/test_module_layout.py::test_cadx_evaluate_public_names_evaluate_a_run`
  no longer imports `UnsupportedCheckType` and reads the sub-check error
  from `checks.json` (decision 3).
- `tests/test_check_expressiveness.py::test_interference_with_one_object_reports_no_pair`
  kept its assertions but reaches the "fewer than two objects" path through
  a one-object run instead of `between: ["obj.left"]`, which decision 6 makes
  invalid.

Not done, by scope: `interference` without `between` on a run with fewer
than two objects still passes with `fallback_reason: "fewer than two objects
selected; no pair to measure"`. The rule of decision 6 applies, but the
check function is in `object_checks.py`, which this ADR does not edit.
