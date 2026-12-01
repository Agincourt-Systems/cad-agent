# ADR 0061 — CLI input and exit contract

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 full code review, proposals 3, 4, and 19

## Motivation

`cadx` is a gate for autonomous agents, so a silent success on bad input is
worse than a crash. The 2026-11-24 review found three such defects at the CLI
boundary:

- `cadx run --params typo.yaml` loads no parameters and reports `ok`, because
  `files.load_yaml` maps a missing file to `{}`. A params file that is a YAML
  list or scalar is passed to `build(params)` unchanged.
- `cadx evaluate` exits 0 when checks fail, while `cadx sweep` and `cadx loop`
  exit 1. A shell or agent that branches on the exit code reads a failed
  evaluation as a pass.
- A published label becomes the export file name `<label>.<ext>` without
  validation. A label containing `/` produces `export_failed` warnings, and
  `..` writes outside the run directory.

## Decision

1. **Explicit `--params` must exist.** `cadx run` and `cadx loop` (the only
   subcommands that take `--params`) default `--params` to "not given". When
   the user passes `--params PATH` and `PATH` does not exist, the command
   prints `{"status": "error", "message": "params file not found: PATH"}` and
   exits 1. When `--params` is omitted, `params.yaml` in the working directory
   is used if it exists, and a missing default file still means "no
   parameters".
2. **The params file must be a YAML mapping.** Whether given or defaulted, a
   params file that does not parse, or parses to anything other than a
   mapping or an empty document, fails the same way (exit 1, message names the
   path and the problem). The check is `files.load_params`, raised as
   `files.ParamsFileError` (a `ValueError`). `runner.run_design` calls it
   before it creates a run directory, so a bad params file leaves no partial
   run. `run_design` gains `params_required` (default `False`) so in-process
   callers, such as the parametric sweep, keep their behavior.
3. **`cadx evaluate` exits 1 when any check fails.** Exit 0 means every check
   passed. The JSON payload on stdout is unchanged. In-process callers of
   `evaluate_run` are unaffected.
4. **One exit-code convention for every subcommand.** 0 means the command did
   its work and the result is a success (checks passed, run ok). 1 means the
   command ran and the result is a failure (failed run, failed check, failed
   sweep set, loop did not converge, hub rejected the publish), or an error
   stopped it (missing run directory, bad params file). 2 means the command
   could not start: an argparse usage error, an invalid option value (`shots
   --views`/`--light`, `publish` without exactly one project selector), or a
   missing optional dependency (`publish` without `apexmesh-client`). The
   existing code already follows this except for `evaluate`; the README
   documents it in one table.
5. **Label rule.** `publish`, `publish_flat`, and `publish_sheet_metal` reject
   a label that is not a string matching `^[A-Za-z0-9_][A-Za-z0-9_-]*$` with
   at most 128 characters, by raising `ValueError` at the design line, before
   the duplicate-label check. The message is
   `label <repr> is invalid: a label must contain only ASCII letters, digits, underscores, and hyphens, and must not start with a hyphen (at most 128 characters), because it is used as the export file name <label>.<ext> and in obj.<label> references`.
   The first draft of this decision was the strictest rule that admitted every
   label in use (`^[A-Za-z][A-Za-z0-9_]*$`). It was widened before merge:
   hyphens and a leading digit or underscore are safe in a file name and in an
   `obj.<label>` reference and are common in part names (`motor-mount`,
   `2020_rail`), so rejecting them would cost design edits and buy no safety.
   A leading hyphen stays rejected because the file would look like a
   command-line option.
   This rule rejects every case the brief lists (non-strings, empty string,
   surrounding whitespace, `/` and `\`, `.` and `..`, a leading dot, NUL and
   control characters) and also `.` anywhere, which would split an
   `obj.<label>.bbox` reference. `publish_part_meta` and `publish_feature` are
   not changed: their keys are never file names.

### Labels in use

Before fixing the rule, every literal label in `tests/`, `README.md`, `docs/`,
and the `cadx init` starter was listed (about 70 distinct labels such as
`plate`, `base`, `main_bracket`, `bracketA`, `bad2`), plus the designs under
`~/code` that use cadx (labels such as `flexure_clamp_1`, `bracket_{xn}_{yn}`,
`guide_post_{index}`). All match the rule. Auto feature ids
`<label>_bend_<n>` and `<label>_hole_<n>` stay free of `.`, `/`, and whitespace under it.
The evaluator splits references on `.`, so a dot in a label was already
unusable in checks.

## Options considered

- **Params: resolve in the CLI only** (check existence before calling
  `run_design`). Rejected: the loop re-reads the file each iteration, and the
  mapping check belongs with the loader. One loader in `files.py` serves both.
- **Params: make every missing path an error, default included.** Rejected:
  many designs and tests run with no `params.yaml`.
- **Exit 2 for a bad params file.** Rejected: 2 is reserved for argparse-level
  invocation errors; a file problem is reported by the same top-level JSON
  error path (exit 1) that a missing run directory uses.
- **Labels: blacklist the dangerous characters only.** Rejected: a blacklist
  admits names that break on other filesystems or in references (`a.b`,
  `a:b`, trailing dot on Windows). The strict allowlist rejects nothing in use.
- **Labels: sanitize to a safe file name.** Rejected: two labels could map to
  one file, which reintroduces the overwrite that `_require_unused_label`
  prevents.

## Success and failure criteria

- Success: `cadx run --params missing.yaml` and `cadx loop --params
  missing.yaml` exit 1 with an error naming the path and create no run
  directory; omitting `--params` with no `params.yaml` still runs; a list or
  unparsable params file exits 1.
- Success: `cadx evaluate` exits 1 on any failed check and 0 when all pass,
  with the same payload.
- Success: every unsafe label in the brief's list raises `ValueError` from
  each of the three publish functions; every label used in the repository
  still publishes; the targeted test files pass.
- Failure: any existing design or test label is rejected, or any existing
  in-process caller of `run_design` or `evaluate_run` changes behavior.

## After Action Report

- **Params.** `files.load_params` and `files.ParamsFileError` implement
  decisions 1 and 2; `cli._params_arg` tells an explicit `--params` from the
  default. `cadx run` and `cadx loop` with a missing explicit file, and `run`
  with a list or unparsable file (given or defaulted), exit 1 with the path in
  the message and create no run directory. Omitting `--params` with no
  `params.yaml` still runs. Met.
- **Evaluate exit code.** `cadx evaluate` exits 1 on a failed check and 0 on
  a pass; the payload is unchanged. 48 existing tests ran the `evaluate` CLI
  with failing checks through a helper that asserted exit 0. They now use a
  `parse_evaluate_json` helper that asserts the exit code matches the payload
  `status` (stronger than before), or assert exit 1 directly
  (`test_rom_enforcement`, `test_kinematic_joints`). One loop stub in
  `test_graceful_evaluation` gained `**kwargs` because `run_design` is now
  called with `params_required`. Met.
- **Exit-code convention.** Only `evaluate` deviated; the README "Exit codes"
  table documents all subcommands. Met.
- **Labels.** The three publish functions reject all 20 unsafe labels in
  `tests/test_input_exit_contract.py` and accept the labels in use. No
  existing test label was rejected in the 263 tests run (the 22 files that
  call `evaluate`, plus the label, registry, worker, loop, packaging, and
  publish files). Met.
- **Red evidence.** `tests/test_input_exit_contract.py` (95 tests): 71 failed
  before the change; the 24 that passed pin behavior that must not change
  (the optional default params file, accepted labels, a passing evaluate).
