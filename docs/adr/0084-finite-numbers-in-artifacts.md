# ADR 0084 — Every JSON artifact and stdout payload holds finite numbers only

- **Status:** accepted
- **Date:** 2026-12-02
- **Source:** LOG.md, 2026-12-01, "Found during this work, out of scope, not
  fixed (proposals)", item D4

## Motivation

JSON has no `NaN` or `Infinity`. Python's `json.dumps` writes them anyway
(`allow_nan=True` is the default), and strict parsers (`jq`, JavaScript's
`JSON.parse`, most typed decoders) reject the whole document. `cadx` is a
gate for agents that read its artifacts with such parsers, so one non-finite
number makes a whole artifact unreadable.

Measured on master `29c0aa6` (scripts run every edge-case design below
through `cadx run`, `evaluate`, `bom`, `compare`, `render`, `shots`, and
`loop`, and parse every artifact with `json.loads(text, parse_constant=<raise>)`):

- **Valid designs write none.** The `cadx init` starter (through `loop`,
  `render`, `shots`, `bom`), a box, a zero-volume face, an empty `Part()`,
  an empty `Compound`, an edge, a vertex, `density=0`, resolved materials, a
  zero-volume part beside a massive one, a folded sheet-metal part, and a
  plate with plain and countersunk holes: every artifact is strict JSON. A
  float division by zero raises in Python rather than giving `NaN`, and the
  kernel returned finite mass properties for every degenerate shape tried.
- **User-supplied non-finite numbers pass straight through.**
  - A requirements file: ADR 0060's `number` kind accepts YAML `.inf`,
    `-.inf`, and `.nan`. `mass_checks` and `check_bend` reject them since
    the previous round (`shared.require_finite`), but `check_scalar_target`,
    `check_clearance`, `check_interference`, and the three feature checks
    echo them into `checks.json` as `expected` or `tolerance`. A `parametric`
    set's `params` are echoed into `checks.json` too.
  - A params file: `params: {width_mm: .inf}` is recorded in
    `diagnostics.json`.
  - A design: `publish_feature(..., diameter=float("nan"))`,
    `publish(..., density=float("inf"))`, a non-finite metadata value, or
    `publish_part_meta(unit_cost=float("inf"))` reach `diagnostics.json`,
    then `spatial.json` (an infinite density also makes the assembly center
    of mass `NaN`), then `bom.json`, and `cadx compare` prints them on stdout.
- **Reading accepts them.** `files.read_json` parses `NaN` and `Infinity`
  (and `1e999`, which overflows to infinity), so an artifact written by an
  older cadx, or edited by hand, feeds non-finite numbers into checks,
  `bom`, and `compare`.
- **Overflow** of finite inputs is the only remaining internal source: a
  difference of two coordinates near `1e308` is infinite. `mass_checks`
  already turns its own overflow into a failed check.

## Decision

1. **Requirements: every number is finite.** In `requirements.py`, the
   `number` kind rejects a non-finite float with `key 'tolerance' must be a
   finite number; got inf`, so the check fails alone as an invalid check
   (the ADR 0060 path), before any check function runs and before a
   `parametric` check deletes an earlier sweep. This covers every
   number-kind key of every check type, nested selectors, DFM rule entries,
   and parametric sub-checks, because they all pass through
   `_schema_problems`. Values the kind table cannot type (kind `any`,
   `list` or `pair` without an item kind, and `mapping` items) are walked to
   any depth, and the first problem per key names the position:
   `key 'support'[2][0] must be a finite number; got inf`,
   `params[0]['width_mm'] must be a finite number; got nan`. That reaches
   `support`, `expected`, `region.min`/`max`, `apex`, `axis`, `targets`,
   `occluders`, `between`, `material`, and `params` sets. The hazard is the
   same at every one of them: the value is either echoed into
   `checks.json` or used in a comparison, where an infinite tolerance or
   bound makes the check pass vacuously and `NaN` makes every comparison
   false. Not walked: `description` and `note` in a check, and `intent` and
   `assumptions` at the top level, which the evaluator never reads or
   echoes. A DFM rule entry with a missing or unknown `rule` name stays
   unjudged, as ADR 0060 left it; `dfm` reports the unknown rule inside its
   `error` string, where a number is text, not a JSON number.
2. **Params: every number is finite.** `files.load_params` raises
   `ParamsFileError` naming the file and the key path (`params file PATH:
   arm.length_mm is inf; a parameter must be a finite number`) for a
   non-finite number at any depth. It runs before a run directory exists
   (ADR 0061), so `cadx run`, `cadx loop` (iteration 1 is a CLI error, later
   iterations a failed iteration, ADR 0074), and each `parametric` set (a
   failed check) stop with that message. This turns a run that worked
   before into a failed one; the reason is that the params are recorded in
   `diagnostics.json`, which then could not be read, and that the strict
   writer of decision 3 would otherwise fail inside the worker's own error
   path and lose the run's diagnostics.
3. **Writing is strict, and names the value.** `files.write_json` never
   writes `NaN` or `Infinity`. It finds the first non-finite number and
   raises `ValueError`: `cannot write PATH: checks[3].observed is inf; JSON
   has no NaN or Infinity`. The location is a JSON path from the document
   root (`.key`, `[index]`, and `["key"]` for a key that is not an
   identifier, such as `objects["obj.a"]`). No artifact writes `null` in
   place of the number: `null` already means "absent" in every artifact
   (`com_height: null`, `base_params: null`), so a substituted `null` would
   be read as "no value" rather than as a defect. Per artifact:
   - `diagnostics.json` and `spatial.json` (written in the worker): the
     `ValueError` is raised inside the worker's `try`, so the run ends with
     `status: "error"` and that message in `errors`, and the design line
     that published the value can be found from the path
     (`features[0].diameter`, `published[0].metadata.density`). No source
     change is needed in `worker.py`; params are finite by decision 2, so the
     error diagnostics can always be written. A design that publishes a
     non-finite number therefore fails where it used to succeed; the
     alternative is artifacts that strict readers cannot read.
   - `checks.json`: a non-finite number in one record is a defect of that
     check (decision 1 removes every requirements-file source, and decision
     4 every artifact source, so only overflow is left). The right result is
     that check failing with the path in its `error`, and the other records
     kept. That needs a hook in `evaluate._evaluate_check`, which this ADR's
     author may not edit; `files.find_non_finite` is provided for it and the
     change is listed for the coordinator. Until it lands, such a record
     makes `cadx evaluate` exit 1 with `cannot write .../checks.json:
     checks[3].observed is inf; ...` and no `checks.json` (ADR 0078
     decision 7 already deleted the old one).
   - `bom.json`, `bends.json`, `render_manifest.json`, `loop.json`, and the
     loop's input-error file: their numbers come from artifacts that are
     finite by decisions 2 to 4, so a raise there is a defect and is
     reported as one (a JSON error with a traceback on stderr).
4. **Reading is strict.** `files.read_json` raises `ArtifactFileError`,
   introduced by the D7 fix (`opus/fix-corrupt-artifact-json`), for a
   non-finite number anywhere in the document, including a literal that
   overflows (`1e999`): `PATH is not strict JSON: objects[0].mass_properties.volume
   is NaN; an older cadx wrote it, or it was edited. HINT`. The hint names
   the command that rewrites the file: `cadx inspect RUN_DIR` for
   `spatial.json` (it re-reads `diagnostics.json`), `cadx run` for
   `diagnostics.json` and `bends.json`, `cadx evaluate` for `checks.json`,
   and `cadx bom` for `bom.json`. Callers handle it as in the D7 fix: exit 1
   for most commands, exit 2 for `compare`, a failed check for `bend` and
   exact `clearance`, a fallback for `interference`. The check functions'
   own `NaN` guards (`require_vector3`, `require_finite`) stay for
   in-process callers.
5. **stdout is strict.** `cli._print` applies the same rule. A non-finite
   number in a payload raises `ValueError` (`cannot print the result:
   PATH is inf; ...`), which `cli.main` reports as a JSON error with exit 1
   and a traceback on stderr: it is a defect, because every payload is
   built from finite inputs.

## Options considered

- **`null` in place of a non-finite number**, everywhere or per artifact.
  Rejected: `null` means "absent" in these artifacts, so a check record with
  `observed: null` reads as "nothing measured", and a defect becomes
  silent.
- **`allow_nan=False` alone.** Rejected: its message (`Out of range float
  values are not JSON compliant`) names neither the file nor the value.
- **Reject only at write time, keep reading permissive.** Rejected: a
  permissive reader feeds an old artifact's `NaN` into a check, and the
  strict writer then fails the whole `checks.json` instead of naming the
  artifact that held it.
- **Validate the publish keywords in `registry.py`** instead of relying on
  the worker's strict write. Rejected for now: `registry.py` is outside
  this change's files, and the strict write already fails the run with a
  path that locates the keyword. A design-line error would be friendlier
  (see the AAR).
- **Leave non-finite params alone and write them as strings in
  `diagnostics.json`.** Rejected: the record would no longer be the value
  the design received.

## Success and failure criteria

Success:

- No input tried makes any `cadx` command write or print `NaN` or
  `Infinity`. Tests parse every artifact and stdout with
  `json.loads(text, parse_constant=<raise>)`.
- A requirements file with `.inf`, `-.inf`, or `.nan` at any number-kind key
  of any check type (parametrized from the kind table, with an assertion
  that the table is not empty), and in the list and mapping values listed
  in decision 1, fails that check alone with a message naming the key.
- A params file with a non-finite number fails `cadx run` with a message
  naming the key, and creates no run directory.
- An artifact holding `NaN`, `Infinity`, or `1e999` is a named error naming
  the file and the path, with a hint.
- Every run that worked before still works, except those named in
  decisions 2 and 3 (non-finite params, a design that publishes a
  non-finite number).
- Fast suite, the brief's kernel test files, ruff, and mypy pass.

Failure:

- A strict writer loses a whole `checks.json` because one record held a
  non-finite number, with no path in the message.
- A valid design (finite inputs) fails.
