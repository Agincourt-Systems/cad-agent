# ADR 0062 — `cadx loop` robustness

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 full code review, proposal 6 and the loop half
  of proposal 5

## Motivation

`cadx loop` (`cadx.loop.loop_until_done`) runs a design, renders it,
evaluates it, and between iterations calls an external agent command to edit
the design. It is meant to run unattended. The 2026-11-24 review found three
ways it stops being useful without a human:

- A failed run (a syntax error, an exception in `build`, a timeout) ends the
  loop at once, before the agent command is called. The agent therefore
  cannot repair an error it introduced itself in the previous iteration.
- `render_run` is called without a guard. A renderer exception (three were
  fixed on 2026-10-31) aborts the whole loop, although evaluation does not
  need images.
- `_run_agent_command` calls `subprocess.run` with no timeout. One hung agent
  command hangs the loop forever.

Today the agent learns about an iteration through environment variables:
`CADX_ITERATION`, `CADX_LAST_RUN_DIR`, `CADX_EVALUATION_STATUS`,
`CADX_REPORT_PATH`, and `CADX_CHECKS_PATH`.

## Decision

1. **A failed run is handed to the agent.** When the run status is not `ok`,
   the loop records the iteration (`run` payload, `render: null`, and an
   `evaluation` stub whose `status` is the run status, as before) and, if an
   agent command is set and iterations remain, calls it. The agent sees
   `CADX_EVALUATION_STATUS` set to the run status (`error` or `timeout`),
   empty `CADX_REPORT_PATH` and `CADX_CHECKS_PATH`, and two new variables that
   every agent call receives: `CADX_RUN_STATUS` (the run status) and
   `CADX_DIAGNOSTICS_PATH` (the run's `diagnostics.json`, which holds the
   error and traceback). The loop then continues.
2. **Final status.** The loop still returns `pass` (exit 0) only after a
   passing evaluation. When the iteration limit is reached and the last run
   failed, the result is `status` = that run status, `reason` =
   `run_failed`, `final_report_path` = `""` (the same payload a one-iteration
   loop returned before). Otherwise it is `fail` / `max_iterations`. Both
   exit 1.
3. **A render failure is a warning.** An exception from `render_run` is
   caught; the iteration records `render: null` and a `warnings` entry
   `{"type": "render_failed", "message": "<ExceptionType>: <message>"}`, and
   evaluation proceeds. (The renderer's own per-view isolation is a separate
   change by another track.)
4. **Agent command timeout.** `cadx loop --agent-timeout-seconds N`, default
   1800; 0 disables the limit; a negative value is an argparse usage error
   (exit 2). The command starts in its own session (process group). On
   timeout the loop sends `SIGKILL` to the whole group, collects whatever
   output was produced, records the agent call with `status:
   "agent_timeout"`, `returncode: null`, and `timeout_seconds`, and stops
   with `status: "error"`, `reason: "agent_timeout"`, exit 1. Each agent
   record also carries `status` `ok` (exit 0) or `failed` (non-zero exit).
   `loop_until_done` takes the limit as `agent_timeout_seconds` (default 1800).

## Options considered

- **Stop on a failed run unless an agent is set.** Rejected: the brief asks
  for one behavior; without an agent the loop re-runs the same design, which
  costs iterations but is harmless and mirrors the failed-evaluation path.
- **Write a synthetic `report.md` for a failed run** so agents need no new
  variable. Rejected: `diagnostics.json` already holds the error; a new
  variable pointing at it is smaller and does not invent a report format.
- **Timeout with `subprocess.run(timeout=...)`.** Rejected: it kills only the
  shell (`shell=True`), so a grandchild such as the real agent process keeps
  running and keeps the output pipes open, and `communicate` blocks.
- **Continue the loop after an agent timeout.** Rejected: a hung agent is
  likely to hang again, and the brief asks the loop to stop.

## Success and failure criteria

- Success: a loop whose first run raises in `build` calls the agent, the
  agent sees `CADX_RUN_STATUS=error` and a readable `CADX_DIAGNOSTICS_PATH`,
  repairs the design, and the loop passes on iteration 2 (exit 0).
- Success: a loop whose runs always fail reaches the iteration limit with
  `run_failed` and exit 1.
- Success: a `render_run` exception yields a `render_failed` warning and the
  evaluation still runs and decides the result.
- Success: a sleeping agent command with a 1 s limit stops the loop within a
  few seconds with `agent_timeout`, exit 1, and its child process is dead.
- Failure: any existing loop test changes outcome, or a timed-out agent's
  process group survives.

## After Action Report

- **Failed run handed to the agent.** `test_failed_run_is_handed_to_the_agent_which_repairs_it`:
  a syntax-error design is repaired by the agent, which saw
  `CADX_RUN_STATUS=error` and a `diagnostics.json` with `status: error`; the
  loop passes on iteration 2. Met.
- **Final status.** Always-failing runs end as `error`/`run_failed` after the
  full iteration limit, exit 1. Met.
- **Render failure.** A raising `render_run` yields one `render_failed`
  warning; the evaluation passes and decides the result. Met.
- **Agent timeout.** `sleep 60 & ...; wait` with a 1 s limit stops the loop
  in about 1 s with `agent_timeout`; the backgrounded child is dead. The CLI
  option works end to end; `-1` is an argparse error (exit 2); 0 disables the
  limit. Met.
- **No regression.** `tests/test_loop_orchestration.py` and
  `tests/test_end_to_end_agent_loop.py` pass unchanged.
- **Red evidence.** `tests/test_loop_robustness.py` (9 tests): 7 failed
  before the change; the 2 that passed pin unchanged behavior (no warning on
  a good render; argparse already exits 2 on the then-unknown option).
