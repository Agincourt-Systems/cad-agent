# ADR 0074 — An input file that breaks in mid-loop is a failed iteration

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-12-01, proposal A8 (and the design-file error of
  proposal B4)

## Motivation

ADR 0062 hands a failed run to the `cadx loop` agent command so the agent can
repair it. The loop still stops when the agent breaks one of the loop's input
files instead of the design's code:

- The agent deletes or corrupts the `--params` file. `runner.run_design`
  calls `files.load_params`, which raises `files.ParamsFileError`; it escapes
  `loop.loop_until_done` and `cadx loop` exits as a CLI error, although the
  agent could fix the file on the next iteration.
- The agent deletes or renames the design file. Since the B4 fix,
  `run_design` raises `runner.DesignFileError` with the same effect.
- The agent deletes or corrupts the requirements file. `evaluate.evaluate_run`
  raises `FileNotFoundError` (an `OSError`) for a missing file; another track
  in this wave makes it raise a named `ValueError` subclass for a file that
  does not parse or is not a mapping. Either escapes the loop as a traceback.

Before the first iteration none of these files has been touched by the agent,
so a bad file there is the user's input error, which ADR 0061 reports as a CLI
error (exit 1, no run directory). That stays.

## Decision

1. **Iteration 1 is unchanged.** An input error raised during the first
   iteration propagates out of `loop_until_done` exactly as today: a bad
   params or design file is the ADR 0061 CLI error with no run directory; a
   bad requirements file keeps its current behavior.
2. **From iteration 2 on, an input error is a failed iteration.** The loop
   catches `ParamsFileError` and `DesignFileError` from `run_design`, and
   `ValueError` or `OSError` from `evaluate_run`. It catches the requirements
   error by base class because the named subclass belongs to another module
   and track; the iteration records the caught class name, so the record
   shows what was caught. The iteration record gains `input_error`:
   `{"type": <exception class name>, "message": <str(exc)>,
   "diagnostics_path": <file of decision 3>}`. The message names the path and
   the problem (ADR 0061 and the B4 fix guarantee this for params and design).
   - A params or design error happens before any run directory exists, so the
     iteration's `run` is a synthetic payload: `run_id` and `artifact_dir`
     `null`, `status` `error`, `published` `[]`, and one `errors` entry. The
     `evaluation` stub is `{"status": "error", "failed": [], "report_path":
     ""}`, as for a failed run (ADR 0062).
   - A requirements error happens after a real run, so `run` is the real run
     payload and `render` the real render; the `evaluation` stub is the same
     `error` stub.
   - In both cases the iteration's status for the loop's accounting is
     `error`, the value ADR 0062 uses for a failed run. No new status value is
     added.
3. **How the agent learns the message: a diagnostics file in the loop
   directory.** The loop writes `<loop stem>.iteration-<N>.input-error.json`
   next to `--loop-path` (for the default, `artifacts/loop.iteration-2.input-error.json`)
   in the shape of a run's `diagnostics.json`: `status` `error` and `errors`
   `[{"type", "message", "traceback": ""}]`, plus `input_error: true`. The
   agent command then runs with `CADX_RUN_STATUS=error`,
   `CADX_EVALUATION_STATUS=error`, `CADX_DIAGNOSTICS_PATH` set to that file,
   `CADX_REPORT_PATH` and `CADX_CHECKS_PATH` empty, and `CADX_LAST_RUN_DIR`
   set to the run directory when one exists and to the empty string when not.
4. **Without an agent command, or on the last iteration,** the iteration flows
   on exactly like a failed run under ADR 0062: the loop re-runs while
   iterations remain, and when the limit is reached on such an iteration it
   returns `status` `error`, `reason` `run_failed`, exit 1. The summary (the
   CLI payload and `loop.json`) then also carries `message`, the input error's
   message, so the cause is visible without opening the iteration record.
5. **A loop that converges is unchanged.** Its summary has no `message` key
   and its fields and exit code are what they were.

## Options considered

- **Pass the message in an environment variable** (`CADX_INPUT_ERROR`).
  Rejected: an agent written against ADR 0062 already reads
  `CADX_DIAGNOSTICS_PATH` when `CADX_RUN_STATUS` is not `ok`; a file in the
  same shape needs no new agent code, and a message can be long or multi-line,
  which environment variables carry poorly.
- **Write the diagnostics file into a new run directory.** Rejected: ADR 0061
  promises no run directory for a bad params or design file, and an empty run
  directory would look like a run to `inspect`, `compare`, and run numbering.
- **Point `CADX_DIAGNOSTICS_PATH` at the real run's `diagnostics.json` for a
  requirements error.** Rejected: that file says the run was `ok` and does not
  contain the requirements error, so the agent could not learn it.
- **Stop at once when no agent command is set.** Rejected: ADR 0062 chose to
  re-run a failed run without an agent ("costs iterations but is harmless"),
  and a second rule for input errors would add a code path with no safety
  gain; the iterations cost only a file check each.
- **Add a status `input_error`.** Rejected: ADR 0062's `error` already means
  "the iteration produced no evaluable result"; the `input_error` record and
  the error `type` say why.
- **Treat a first-iteration input error as a failed iteration too.** Rejected
  by the brief and ADR 0061: before the agent runs, the bad file is the user's.

## Success and failure criteria

- Success: an agent that deletes the params file on iteration 1 and restores
  it on iteration 2 sees `CADX_RUN_STATUS=error` and a readable
  `CADX_DIAGNOSTICS_PATH` naming the params file, and the loop passes on
  iteration 3 (exit 0).
- Success: the same holds for a deleted design file and a deleted
  requirements file.
- Success: a first-iteration bad params file is still the ADR 0061 CLI error
  with no run directory.
- Success: without an agent command, or when the break happens on the last
  iteration, the loop ends `error`/`run_failed`, exit 1, with the message in
  the summary and no traceback.
- Failure: a loop that converged before reports differently, or a
  first-iteration input error stops being a CLI error.

## After Action Report

- **Agent repairs a broken params file.** `test_agent_repairs_a_params_file_it_broke`
  (deleted and corrupted): the agent saw `CADX_RUN_STATUS=error`,
  `CADX_EVALUATION_STATUS=error`, an empty `CADX_LAST_RUN_DIR`, and a
  diagnostics file whose error is a `ParamsFileError` naming `params.yaml`;
  the loop passed on iteration 3 with runs `0001` and `0002` only. Met.
- **Design and requirements files.** A deleted design file
  (`DesignFileError`) and a deleted requirements file (`FileNotFoundError`,
  with `CADX_LAST_RUN_DIR` set to the real run) are repaired the same way and
  the loop passes on iteration 3. A `ValueError` subclass raised by
  `evaluate_run` is caught by base class and recorded under its own class
  name. Met. A requirements file that does not parse raises
  `yaml.YAMLError` from `evaluate_run` today, which is neither a `ValueError`
  nor an `OSError`, so it is caught only once the other track's named
  `ValueError` subclass merges; no test here covers the real unparsable file.
- **Iteration 1 unchanged.** A list-valued params file still raises
  `ParamsFileError` with no run directory, and a missing requirements file
  still raises `FileNotFoundError`. Met.
- **No agent, or the last iteration.** A design that deletes its own params
  file ends `error`/`run_failed` after 3 iterations with `message` in the CLI
  payload and in `loop.json`; a break on the last iteration ends the same way
  without calling the agent; the CLI prints JSON with no traceback. Met.
- **Converging loops unchanged.** `tests/test_loop_robustness.py`,
  `tests/test_loop_orchestration.py`, and `tests/test_end_to_end_agent_loop.py`
  pass unchanged, and a summary carries `message` only after an input error.
- **Red evidence.** `tests/test_loop_input_failure.py` (11 tests): 9 failed
  before the change; the 2 that passed pin the unchanged first-iteration
  behavior.
