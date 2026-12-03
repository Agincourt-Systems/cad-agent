# CAD Agent Harness

`cadx` is a local CAD-as-code harness for coding agents. It lets an agent edit
ordinary `build123d` Python files, run them, collect CAD artifacts, inspect
spatial facts, render deterministic visual summaries, and evaluate requirement
checks with minimal human input.

The first implementation is intentionally CLI-first. MCP and richer browser
viewer integrations can wrap the same run artifacts once the local contract is
stable.

![Shaded render of a four-part mated assembly: base plate, tower, revolute-posed swing arm, and pivot boss](docs/images/cad-output.png)

![Materials showcase: aluminum plate, carbon-fiber frame, steel barrel with translucent glass lens, black-oxide bolts, and brass knob](docs/images/materials-output.png)

## Status

- Works: `cadx run`, `inspect`, `render`, `shots`, `evaluate`, `sweep`,
  `compare`, `bom`, `loop`, `publish`; build123d parts, assemblies with mates,
  sheet metal with flats and bend tables, materials, mass properties, and the
  requirement check types listed below. ADRs 0001–0089 are implemented and
  merged.
- In progress: none. No ADR is active.
- Broken or missing: a check of type `symmetry` or `visual` fails as
  "specified but not implemented". Dict geometry cannot be rotated (ADR
  0085). Proposals are in `LOG.md`.

## Development

- Install (fjord has no `python3-venv`):
  `python3 -m pip install --user -e '.[cad,render,test]'`.
- Install the linter and type checker: `python3 -m pip install --user -e '.[dev]'`.
- Do not add `-q` to pytest: `addopts` in `pyproject.toml` already sets it,
  and a second one suppresses the `N passed` line that makes a run readable
  as a gate. `addopts` also sets `--strict-markers`.
- The `kernel` marker (ADR 0068) marks every test that needs the CAD kernel
  (build123d/OCP), in-process or through a `cadx` run of a design. Mark a new
  test `@pytest.mark.kernel` (or the file with `pytestmark`) when it does.
- Each logical unit of work is gated by three checks, all of which must
  pass: the fast suite, `ruff check src tests`, and `python3 -m mypy`.
- Fast suite: `python3 -m pytest -m "not kernel" --block-kernel`. 1,830
  tests, 66 s on fjord.
  `--block-kernel` makes build123d and OCP unimportable in the test process
  and every subprocess it spawns, so an unmarked kernel test fails instead of
  passing or skipping. Kernel-marked files that cannot import show as skips.
  Without the flag the same tests take about as long (70 s against 66 s on
  fjord), because a run of plain dict geometry does not import build123d
  (ADR 0077); keep the flag in the gate because it proves the marking.
- Extended suite (gate before merge, and before a commit that changes kernel
  behavior): `python3 -m pytest`. 2,416 tests (1,830 fast + 586 `kernel`),
  8.5 minutes on an otherwise idle fjord.
- Lint: `ruff check src tests` (clean). Defect rules only (pyflakes, bugbear,
  and the pycodestyle import/statement/syntax/escape classes); no formatter
  and no import sorting.
- Types: `python3 -m mypy` (clean; checks `src/cadx`, configuration in
  `pyproject.toml`).
- ADRs are in `docs/adr/`; coverage rationale is in `docs/coverage.md`.

## Quick Start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .[cad,render,test]
cadx init
cadx run design.py --params params.yaml
cadx inspect artifacts/runs/0001
cadx render artifacts/runs/0001
cadx shots artifacts/runs/0001 --views iso,side,top,front
cadx evaluate artifacts/runs/0001 --requirements requirements.yaml
cadx loop design.py --params params.yaml --requirements requirements.yaml --agent-command "<agent command>"
```

`inspect` is optional before `evaluate`: `run` already writes `spatial.json`
with the detected features, and `evaluate` reads it directly. Run `inspect`
when you want to (re)write and read `spatial.json` yourself — for direct
viewing or before `compare`, which consumes the inspected form.

`--artifact-root` names the directory that *holds* the numbered run
directories; each run is written directly under it as a zero-padded number.
`--artifact-root out` therefore produces `out/0001/`, `out/0002/`, … (not
`out/runs/NNNN/`). The default root is `artifacts/runs`, so the default run
directory is `artifacts/runs/0001`. In all cases the `artifact_dir` field in
the `run` JSON is the authoritative path — read it rather than reconstructing
the layout.

`cadx shots` renders shaded PNG screenshots of the run's primary STL (the
combined `assembly.stl` when a run has ≥2 parts, else the single part) from
several named cameras — `iso`, `top`, `side`, `front`, `rear` — writing
`shaded_<camera>.png` (default views `iso,side,top`; `--out DIR` to redirect).
It is the shared, on-demand version of a multi-angle screenshot script;
`render` still produces only the isometric shaded view in its contact sheet.

`render` and `shots` produce each view, section, raster, and camera inside
its own guard (ADR 0063). A failure costs that one output: its file is not
written (a stale one is deleted), it is left out of the manifest, and a
warning `{"type": "render_view_failed", "kind": "view|section|raster|shot",
"view", "exception", "message", "path"}` is added to `warnings` (in the
`render` payload and `views/render_manifest.json`, and in the `shots`
payload). The command exits 0 with `status: "ok"` when at least one output
was produced, or when there was nothing to render. It exits 1 with
`status: "error"` and a `message` only when every attempted output failed;
`render` still writes the contact sheet (placeholders only) and the manifest.
A view or section that comes out empty without failing (a section plane that
misses the part) is also left out and its stale SVG deleted, with no warning;
an unreadable STEP export deletes every stale view and section SVG.

If `build123d` is not installed, `cadx run` still starts and reports a clear
dependency error when the design source imports `build123d`.

`--params` (on `run` and `loop`) names a YAML mapping of design parameters.
When it is omitted, `params.yaml` in the working directory is used if it
exists and a missing file means "no parameters". A path given explicitly must
exist. A params file that does not parse, or is not a mapping, fails the
command with `{"status": "error", "message": ...}` naming the file and exit 1,
before any run directory is created. A design path that does not exist, or is
not a regular file, fails `run` and `loop` the same way with the message
`design file not found: PATH`.

### Exit codes

Every subcommand prints one JSON object on stdout. An error that stops a
subcommand prints `{"status": "error", "message": ...}`.

| Subcommand | Exit 0 means | Exit 1 means |
|---|---|---|
| `init`, `inspect`, `render`, `shots`, `compare`, `bom` | the artifacts were written | an error stopped the command |
| `run` | run `status` is `ok` | the run failed (`error`, `timeout`), the design file is missing, or the params file is missing or malformed |
| `evaluate` | every check passed | at least one check failed (a check of unknown `type` is a failed check), or an error stopped the command (including a requirements file that is missing or defines no checks); after an error no `checks.json` remains |
| `sweep` | every parametric set passed | at least one set failed, the requirements file has no `parametric` check, or an error |
| `loop` | an evaluation passed | the iteration limit was reached, the agent command failed, an input file (design, params, requirements) is missing or malformed, or an error |
| `publish` | the run was published | the hub rejected it, or an error |

A run directory that does not exist, or is not a directory, stops every
subcommand that takes one (`inspect`, `render`, `shots`, `evaluate`, `sweep`,
`compare` on either side, `bom`, `publish`) with the message
`run directory not found: PATH`, exit 1, no traceback, and nothing written.
It is checked before any option value. A run directory that lacks the file a
command reads stops it the same way with `run directory PATH has no NAME`:
`diagnostics.json` for `inspect`, `shots`, and `bom` (and for `render` when
there is no `spatial.json` to read), and `spatial.json` for `evaluate` and
`bom`. `compare` keeps exit 2 for a directory without `spatial.json`,
`publish` names a missing `diagnostics.json` itself, and a `parametric`
check fails alone when the run has no `source_snapshot.py`.

A JSON artifact that exists but is not a JSON object (`spatial.json`,
`diagnostics.json`, `checks.json`, `bom.json` truncated by a killed run,
empty, not UTF-8, or hand-edited to a list) stops the command that reads it
with a message that starts with the file's path and gives the reason (`PATH
is not valid JSON: Expecting value: line 1 column 14 (char 13)`, `PATH is
malformed: the top level is a list, not an object`), exit 1, no traceback.
An artifact that holds `NaN` or `Infinity` stops the command the same way
(ADR 0084, see "Artifact Contract").
`compare` reports it with exit 2, like its other input errors. A `bend` check
with a corrupt `bends.json`, and an `interference` or exact `clearance` check
with a corrupt `diagnostics.json`, fail or fall back alone with that message.

Exit 2 means the command could not start: an argparse usage error, an invalid
option value (`shots --views`/`--light`, `publish` without exactly one of
`--project`/`--project-id`), or a missing optional dependency (`publish`
without `apexmesh-client`).

### `cadx loop`

Each iteration runs the design, renders it, and evaluates it. It stops with
`pass` at the first passing evaluation. Otherwise, while iterations remain,
it runs `--agent-command` in the working directory and starts the next
iteration. The agent reads the iteration from environment variables:
`CADX_ITERATION`, `CADX_LAST_RUN_DIR`, `CADX_RUN_STATUS` (`ok`, `error`, or
`timeout`), `CADX_DIAGNOSTICS_PATH` (the run's `diagnostics.json`, which
holds the error and traceback of a failed run), `CADX_EVALUATION_STATUS`
(`fail`, or the run status when the run failed), `CADX_REPORT_PATH`, and
`CADX_CHECKS_PATH` (both empty when the run failed).

- A failed run (syntax error, exception in `build`, timeout) is passed to the
  agent so it can repair it; the loop does not stop there.
- From iteration 2 on, a params, design, or requirements file that is missing
  or malformed is a failed iteration too (ADR 0074): the iteration records
  `input_error`, the agent sees `CADX_RUN_STATUS=error` and a
  `CADX_DIAGNOSTICS_PATH` file beside `loop.json`
  (`loop.iteration-N.input-error.json`, shaped like `diagnostics.json`), and
  `CADX_LAST_RUN_DIR` is empty when no run directory was created. On
  iteration 1 the same file is a CLI error, as for `cadx run`. The design
  and requirements files are checked before the first run, so a missing
  design, or a requirements file that is missing or defines no checks,
  creates no run directory.
- A render error is recorded as a `render_failed` entry in the iteration's
  `warnings` and the evaluation still runs.
- A check of unknown `type` is a failed check (ADR 0078): the evaluation's
  `checks.json` carries its error and the agent is called as for any failed
  check.
- `--agent-timeout-seconds` (default 1800, 0 disables) limits each agent
  call. On timeout the agent's whole process group is killed, the agent
  record has `status: "agent_timeout"`, and the loop stops.

The result `reason` is `checks_passed` (exit 0), or `max_iterations`,
`run_failed` (the limit was reached on a failed run; `status` is the run
status; the result also has `message` when that failure was an input file),
`agent_failed` (non-zero agent exit), or `agent_timeout` (all exit 1). `artifacts/loop.json` records every iteration.

## Artifact Contract

Each successful run creates:

- `source_snapshot.py`
- `params.resolved.yaml`
- CAD exports when the runtime supports them
- `spatial.json`
- `diagnostics.json`
- `checks.json` after evaluation
- `report.md` after evaluation
- `views/contact.png` after rendering
- `views/shaded_iso.png` after rendering
- `artifacts/loop.json` after loop orchestration

The CAD export set varies with the run's part count and geometry, so predict
it from the run rather than assuming a fixed list:

- A **combined `assembly.step`/`.stl`/`.glb`** is emitted only when a run has
  **≥2 real parts**; a single-part run exports just that one part.
- **Every published constant-thickness prism auto-flattens to `<label>.dxf`**
  even when it was not published as a sheet-metal part (this is the ADR 0013
  flat-pattern path recognizing a plate-like solid). This holds in single-part
  and multi-part runs alike. A solid that is not a constant-thickness prism is
  skipped with an `autoflatten_skipped` warning.

Labels must be unique within a run: a second `publish` or
`publish_sheet_metal` with a label that is already published raises a
`ValueError` at that design line, because each export is written to
`<label>.<ext>` and each check resolves `obj.<label>`. For the same reason
`publish`, `publish_flat`, and `publish_sheet_metal` accept only a label that
contains only ASCII letters, digits, underscores, and hyphens, does not start
with a hyphen, and has at most 128 characters (`plate`, `bracket_2`,
`motor-mount`, `2020_rail`); any other label (`a/b`, `..`, `.hidden`, `a.b`,
`-plate`, `" plate"`) raises a `ValueError` naming it.

`diagnostics.json` lists every export the run actually wrote; treat it as the
authoritative artifact index.

Every JSON artifact and every stdout payload is strict JSON: it never holds
`NaN` or `Infinity` (ADR 0084), so `jq` and `JSON.parse` read it. A design
that publishes a non-finite number (a feature `diameter=float("nan")`, an
infinite `density`) fails its run with `cannot write PATH/diagnostics.json:
features[0].diameter is nan; JSON has no NaN or Infinity` in `errors`. An
artifact written by an older cadx, or edited, that holds `NaN`, `Infinity`,
or an overflowing literal such as `1e999` is rejected when read, exit 1
(`compare`: exit 2): `PATH is not strict JSON:
objects[0].mass_properties.volume is NaN; an older cadx wrote it, or it was
edited`, followed by the command that rewrites the file (`cadx inspect
RUN_DIR` for `spatial.json`, `cadx evaluate` for `checks.json`, `cadx bom`
for `bom.json`, `cadx run` for `diagnostics.json` and `bends.json`). A check
whose own arithmetic overflows (a clearance between coordinates near the
float limit) fails alone with `check produced a non-finite number`, and the
other checks are recorded.

### Detected features in `spatial.json`

`spatial.json` merges published features with features detected from each
part's STEP export (`detected: true`): planar datums, slots, and full
cylinders and cones. A `slot` is an obround through slot found from its two
half-cylinder ends in any pose, with `center`, `axis` (its length direction),
`width`, and `length` (overall, end to end), in mm. `hole_to_edge` measures a
slot that runs diagonally at its true reach toward each edge,
`(length - width) / 2 * |u| + width / 2` for direction component `u`. A full
cylinder carries `convex` (ADR 0066):

- `cylindrical_boss` (`convex: true`): material inside the surface, with
  `height` (axial length, mm) and `through: false`.
- `cylindrical_hole` (`convex: false`): material around it, at any depth.
  `through: true` means the hole is open at both ends, so a hole through one
  flange of a larger part is through; it has `length` (mm), the length of its
  cylinder, which is the thickness of the wall it passes through (ADR 0086).
  A hole that is not through (blind, or
  the wide bore of a counterbore, which ends on its shoulder) has `depth` (mm),
  the length of its cylinder. An end is closed by a flat floor or shoulder, and
  by a cone, sphere, or torus about the hole's axis that comes inside the
  bore's radius without first growing past it: a ball end, a drill point of
  any angle, a filleted floor, or a conical step down to a narrower bore. A
  countersink, a filleted mouth, a cross bore, or a cavity wider than the bore
  leaves the end open.

A full conical face (a countersink, a chamfered bore or boss, a taper) is a
`conical_hole` (`convex: false`, with `depth`) or a `conical_boss`
(`convex: true`, with `height`), ADR 0073. It carries `diameter_major`,
`diameter_minor` (0 when the cone reaches its apex), `included_angle_deg` (the
full apex angle, so a standard countersink reads 82 or 90), `center` (on the
axis, mid-extent), and `axis` (from the narrow end toward the wide end). It has
no `diameter`, so hole rules and `cadx bom` hole counts do not count it as a
hole. A conical hole whose narrow end meets a coaxial `cylindrical_hole` of
the same diameter names that hole in `countersink_of` (the publication's id
when a publication absorbed the detected hole); `hole_to_edge`, `min_web`,
and `hole_to_bend` then measure that hole at the countersink's
`diameter_major` (ADRs 0079, 0083).

Detected ids are `feat.auto_<label>_<kind>_<n>`, numbered per kind. When a
detection confirms a publication, the publication keeps its id and every value
it states, gains `confirmed_by_detection: true`, and gains the detected facts
it lacks (for example `axis`, `through`, `convex`, `depth`); `detected_fields`
lists those added keys. `source_object` and `detected` are never copied.

The harness is designed so text-only agents can reason from JSON and
multimodal agents can inspect the rendered contact sheet and shaded CAD image.

## Comparing runs

`cadx compare LEFT_RUN RIGHT_RUN` reads both runs' `spatial.json` (and
`checks.json` when both runs have one) and prints one JSON object (ADR 0065):

```json
{
  "status": "ok", "left": "artifacts/runs/0001", "right": "artifacts/runs/0002",
  "changes": {
    "objects": {"obj.plate": {"bbox.size": [0, 0, 0], "bbox.min": [5, 0, 0], "...": "..."}},
    "objects_added": ["obj.tab"], "objects_removed": [],
    "features": {"added": [], "removed": [],
                 "changed": {"feat.hole": {"center": {"left": [10, 0, 0], "right": [12, 0, 0]}}},
                 "renumbered": {}},
    "checks": {"changed": {"width": {"left": "pass", "right": "fail"}}, "added": [], "removed": []}
  },
  "summary": {"identical": false, "tolerance": {"relative": 1e-06, "absolute": 1e-06},
              "checks_compared": true, "counts": {"objects_added": 1, "...": 0}}
}
```

- `changes.objects` has one entry per object id present in both runs, with
  `right - left` for each metric present on both sides: `bbox.size`,
  `bbox.min`, `bbox.max`, `bbox.center`, `mass_properties.center_of_mass`,
  `placement.position`, `placement.orientation` (vectors), and
  `mass_properties.volume`, `.area`, `.mass`, `topology.solids`, `.faces`,
  `.edges`, `.vertices` (numbers). Deltas are reported even when zero. A
  metric present on only one side is listed in `one_sided` instead.
- `changes.features.changed` lists only features whose record differs, with
  each differing field's left and right value (`null` where a field is
  absent).
- Features are paired across the runs before they are compared (ADR 0071).
  A feature with an authored id is paired by id. A detected feature
  (`detected: true` and an id starting `feat.auto_`) is numbered in
  detection order, so it is paired by geometry instead: same `kind`, same
  `source_object`, and `center`, `normal`, `axis` (up to sign), `diameter`,
  and `width` each equal within the tolerance below; the nearest candidate
  wins, each feature pairs once, and ties go to the lower ids. An added hole
  that renumbers the others therefore shows as one entry in `added`, and
  `changes.features.renumbered` maps each renumbered left id to its right
  id. A renumbering alone is not a change. `changed` is keyed by the left
  id, and other facts (`through`, `depth`, `area`) are reported there.
- Detected features that geometry does not pair are then paired by least
  displacement (ADR 0080). For each `kind` and `source_object`, the pass
  makes as many pairs as there are ids present in both runs (the pairs that
  same-id pairing would make, so `added` and `removed` are as long as under
  id pairing), and chooses them to minimise the total squared distance
  between paired `center`s. Two records with different ids may pair only
  when their other locating facts (`normal`, `axis`, `diameter`, `width`)
  agree within the tolerance; a resized hole pairs only with its own id.
  Equal totals go to the pairing that keeps the most ids. A part moved by a
  parameter edit, or a plate whose faces moved when it was resized, shows
  each moved feature once under `changed` with its left and right `center`,
  and `renumbered` stays empty. When an edit adds a feature that is
  detected first and also moves the others, the added feature is the one
  in `added` and the moved ones are `changed` and `renumbered`. Limits: an
  added or removed feature combined with a move larger than about half the
  feature pitch, or larger than the gap between the added feature and the
  nearest old one, can be read as the shorter move; a pattern moved by exactly
  its pitch pairs its coincident features geometrically (one removed, one
  added); a rotation is not modelled. The pass is an exact assignment,
  solved over near pairs and proved optimal over all pairs. In the worst
  of five measured edits (rigid move, widened plate, hole added with a
  small or a 1.3-pitch move, random scatter) a group takes 0.4 s at 500
  features and 3.5 s at 2,000, and would take 25 s at 8,000; the geometric
  pass looks candidates up in a hash grid and adds 0.05 s at 500 features
  and 0.2 s at 2,000. A group whose assignment would have more than 2,500
  rows (left records plus right records minus the ids in both runs), or
  more than 500 rows and a solution that needs more than a fixed amount of
  work (about 5 s), is paired by id instead, as before ADR 0080, so the
  cost stays bounded; the result is the same unless the edit renumbered
  that group.
- `changes.checks` is `null` when either run has no `checks.json`
  (`summary.checks_compared` is then `false`).
- `summary.identical` is true exactly when every count in `summary.counts`
  is zero: no object, feature, or check was added or removed, no check
  changed status, and every compared number agrees within
  `math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)`.
- A run directory without `spatial.json` prints
  `{"status": "error", "message": ...}` naming it, and exits 2 (a path that
  is not a directory exits 1; see "Exit codes"). So does a
  vector metric (or a `bbox.min`/`bbox.max` used for `bbox.center`) that is
  not three finite numbers; the message names the object, metric, and run
  (ADR 0072). So does a malformed `spatial.json`: a top level that is not an
  object, an `objects` or `features` value that is present but not a list
  (`null` included), an object without a string `id`, or a feature whose
  `id` is not a string; the message names the file and the key. A feature
  entry with no `id` at all is skipped. So does a scalar metric present on
  both sides that is not a number, and a malformed `checks.json`:
  a top level that is not an object, a `checks` value that is present but
  not a list, a check whose `id` is neither a string nor an integer, or two
  checks with the same `id` (either status would hide the other). An integer
  `id` is reported as its decimal string. A check entry that is not an
  object or has no `id` is skipped.
- A `spatial.json` or `checks.json` that holds `NaN` or `Infinity` is
  rejected when read (ADR 0084), exit 2, with the file and the value's path
  in the message, so no such value is ever paired, compared, or reported.

## Requirement check types

`requirements.yaml` drives autonomous convergence. It is a YAML mapping whose
top-level keys are `checks` (the list of checks), `units` (only `mm`: every
value is compared in millimeters, without conversion), and the free text
`intent`, `assumptions`, `description`, and `note`, which are not interpreted
(ADR 0069). `cadx evaluate` and `cadx sweep` stop with
`{"status": "error", "message": ...}` naming the file and exit 1 when the
file is missing (the default `requirements.yaml` included), does not parse,
is not a mapping, has any other top-level key, or defines no checks (an empty
file, no `checks`, or `checks: []`). A gate with nothing to check never
reports `pass`. For the same reason `cadx sweep` fails when the file has no
`parametric` check. `cadx loop` checks the file before its first run and
stops with the same error.

`cadx evaluate` deletes the run's `checks.json` and `report.md` before it
reads anything, and writes them again only when every check has been
evaluated (ADR 0078). A command that stops with an error (a requirements
file error, no `spatial.json`) therefore leaves no earlier result that could
be read as current. `cadx sweep` writes no result file and leaves
`checks.json` alone.

`cadx evaluate` supports these check `type`s:

- `dimension` — a scalar bounding box / size / distance against `equals` or a
  `min`/`max` range with `tolerance`.
- `topology` — expected solids/faces/edges/vertices counts.
- `clearance` — minimum gap between two objects; AABB by default, exact BREP with
  `method: exact`. An unknown label or a reference without `obj.` fails that
  check with an `error` naming it; the rest of the file still evaluates.
- `feature_count` — number of selected features against `equals` or a
  `min`/`max` range (ADR 0059).
- `feature_dimension` — a `property` of every selected feature against
  `equals` or a `min`/`max` range with `tolerance`; an empty selection fails.
  Both feature checks select with `selector: {id}` or
  `selector: {kind, source_object}` (either key optional; `source_object` is
  `obj.<label>`), the grammar `feature_alignment` uses. A top-level `kind` is
  shorthand for `selector.kind`; giving both fails the check. No selector
  selects every feature.
- `feature_alignment` — two features (holes) are coaxial and diameter-compatible.
- `interference` — no pair of solids overlaps (BREP intersection volume). The
  record's `method` is `exact` when every selected object has a STEP export.
  Otherwise every pair uses bounding-box overlap, `method` is `aabb`, and the
  record adds `fallback_reason` and `objects_without_step`. Without
  `between` the check ranges over every object; on a run with fewer than two
  objects it fails with an `error` giving the object count, since there is
  no pair to measure.
- `center_of_mass` — a part or assembly center of mass at a target point/region.
  The observed center of mass (for `stability` too), `expected`, `region.min`,
  and `region.max` must each be three finite numbers, and `tolerance` must be
  finite; anything else fails the check with an `error` naming the field
  (ADR 0072).
- `stability` — the projected center of mass lies inside a support polygon.
  Each `support` point must be two finite numbers `[x, y]`, and `min_margin`,
  `com_height`, and `min_tip_angle_deg` must be finite; anything else, or an
  empty `support` list (no support polygon), fails the check with an `error`
  naming the field. A record never holds `Infinity` or `NaN`.
- `view_cone` — targets lie inside a field-of-view cone (apex point, `axis`
  direction, `half_angle_deg`), with an optional unobstructed-sightline check.
  Each target object is tested by its bounding-box corners **and** center (all
  must be inside); an explicit `[x, y, z]` target is tested as a single point.
  `apex` is a world point or a reference (e.g. `obj.<label>.center`). With
  `occluders:` present, the apex-to-point sightline must miss every occluder's
  bounding box (an AABB approximation that errs toward reporting occlusion). A
  failing target names its worst point, angle, and reason
  (`angle_exceeds_half_angle` / `behind_apex` / `occluded`).
- `bend` — sheet-metal bend count/angle/radius/direction from `bends.json`.
  Without `object` the clauses span every sheet-metal part in the run; with
  `object: obj.<label>` they judge only that part's bends. An `object` that is
  not a published part fails the check with an `error`. An `angle` or
  `inside_radius` clause matches only a row that states that value (a row
  with `inside_radius: 0` matches `inside_radius: 0`; a row without one does
  not). A row value the clause reads that is not a finite number, or a
  non-finite clause or `tolerance`, fails the check with an `error` naming the
  row or field.
- `manufacturability` — laser/sheet DFM rules (min hole diameter, slot width,
  web, hole-to-edge, bend radius, hole-to-bend, min flange) parameterized by
  thickness. Each rule's limit is an absolute `min` (mm) or `factor * thickness`.
  The hole rules (`min_hole_diameter`, `hole_to_edge`, `min_web`,
  `hole_to_bend`) measure `cylindrical_hole` features, blind holes included;
  a `cylindrical_boss` is not a hole and is not measured.
  - A countersunk hole (a `conical_hole` whose `countersink_of` names the
    bore) is measured by `hole_to_edge`, `min_web`, and `hole_to_bend` at the
    widest countersink's `diameter_major`, where the material ends at the
    surface, even when the check's `kind` or `exclude_detected` leaves the
    cone unselected (ADRs 0079, 0083). Such a violation adds `countersinks`,
    a list of `{feature, countersink, diameter}` (bore id, cone id, mm);
    `features` still names the bore. The cone's own `center` is never read,
    so a cone detected on a folded sheet part widens the flat-frame authored
    hole it names. `min_hole_diameter` keeps the bore diameter, and a cone
    with no bore is not a hole.
  - `min_web` measures two holes between their axis lines where they share a
    wall (ADR 0086). Two `cylindrical_hole` features on one object with
    parallel axes and axis lines within 0.05 mm have no web: they are steps
    of one hole (a counterbore's narrow and wide bore) or one drilling
    through two walls. Two holes with parallel axes that both record an
    axial span (`length` when through, `depth` otherwise) are measured by
    the distance between their axis lines when their cylinders share a
    height, and are not reported when they do not (holes in the two walls
    of a channel). Each step of a counterbore still pairs with every other
    hole in its wall, so a neighbour is measured from the wide bore. A
    through hole with no `length` (a hole that only a publication
    describes) spans the material thickness when the check states
    `thickness` or the object carries sheet metadata; the bounding box is
    not used for this. State `length` or `depth` on a published hole to
    give its span directly. Any other pair (a slot, axes that are not
    parallel, a hole with no `axis` or no span) is measured between
    centers. A hole's present `axis` must be three finite
    numbers.
  - `min_bend_radius` defaults to a **conservative** `1.0 * thickness` floor. A
    fab house often forms tighter than that generic floor (e.g. SendCutSend
    verifies a 0.81 mm inside radius on 2.29 mm 5052, ~0.35 t). A design working
    to a shop's **published radius table** must pass an explicit `min` to admit
    the verified tighter radius (`min: 0` disables the rule). The default is
    never silently weakened, so a design that declares no verified radius stays
    protected.
  - `min_flange` checks every flange of a bent part (each outer leg and each
    interior web of a U-channel) against a minimum formable length, defaulting
    to `4.0 * thickness`. It reads the published `bend` features (flat-pattern
    frame) and the developed `blank_length`; without a blank length only the
    interior webs are checked.
  - Parts published through `publish_sheet_metal` carry a `sheet` metadata
    block (`blank_length`, `blank_width`, `thickness`), so `min_flange`,
    `hole_to_edge` with `frame: flat`, and every thickness-relative limit
    resolve those facts automatically; explicit check/rule parameters always
    win. Hand-published features on non-sheet parts still need the explicit
    parameters.
  - Holes authored via the `holes=` API compose cleanly with the sheet DFM
    rules. The authored hole is bored out of the folded solid, so STEP
    auto-detection would otherwise re-observe it as a phantom folded-frame
    `cylindrical_hole` and false-positive `hole_to_bend` / `hole_to_edge`; the
    inspector now suppresses that duplicate re-detection (marking the authored
    hole `confirmed_by_detection`), so `hole_to_bend` runs coherently on a
    hole-bearing bent part with no extra scoping. A check may also set
    `exclude_detected: true` to drop every auto-detected feature and gate only
    authored/published geometry.
- `parametric` — re-run the design across multiple parameter sets and aggregate
  ordinary sub-checks (tolerance/stack-up studies); see `cadx sweep`.

`symmetry` and `visual` are listed in the specification but are **not yet
implemented**. A check of either type, or of any other unknown `type`, fails
alone (ADR 0078) with an `error` that names the type, suggests the closest
known type, and lists the known types, for example `unknown check type
'dimenson' (did you mean 'dimension'?); known types: bend, ...`; for
`symmetry` and `visual` it says `is specified but not implemented`. The other
checks still evaluate. Inside a `parametric` check such a sub-check fails the
parametric check before any set runs. `cadx sweep` evaluates every entry
that is not of a known non-parametric type, so a misspelt
`type: parametrc` fails there too instead of being skipped.

No check aborts the evaluation, and no check passes without comparing
something:

- A malformed check (a missing key, a wrong shape, a feature without the
  property the check needs, a kernel error) fails alone with an `error`, and
  the other checks still evaluate. A feature `center` or `axis` that
  `feature_alignment` or the `min_web` rule reads must be three finite
  numbers; anything else (two components, a boolean, a string, NaN) is such
  an `error`, naming the feature and field (ADR 0072). An entry with no `id` is reported as
  `check[<position>]`.
- Check ids name the checks everywhere (`failed`, `report.md`, the sweep
  directory, `cadx compare`), so the file is rejected when they cannot
  (ADR 0089): each `id` must be a string or an integer, and no two checks
  may share one (`id: 7` and `id: "7"` are the same id). `cadx evaluate`,
  `sweep`, and `loop` then exit 1 before anything runs, with `requirements
  file PATH: checks[2] repeats the id 'width' of checks[0]` or `checks[1]
  has an id that is not a string or an integer: 7.5`. Sub-check ids inside a
  `parametric` check are local to it and are not judged.
- Every check is validated against the key table below before it runs
  (ADR 0060). An unknown key (for example the typo `equal: 80`), a missing
  required key, a value of the wrong kind, a list shorter than the table
  says (an empty `parametric` `checks`, an `interference` `between` of fewer
  than two objects), or none of the "at least one of" keys fails that check
  with an `error` that names the key, suggests the closest allowed key, and
  lists the allowed keys. Sub-checks of a `parametric` check are validated
  before any set runs.
- Every number in a check must be finite (ADR 0084). YAML `.inf`, `-.inf`,
  or `.nan` at a "num" key fails that check alone with `key 'tolerance' must
  be a finite number; got inf`. Lists and other values the table does not
  type (`support`, `expected`, `region.min`, `apex`, `axis`, `between`,
  `material`, the `params` sets) are searched to any depth, and the error
  gives the position: `key 'support'[2][0] must be a finite number; got
  inf`, `params[0].width must be a finite number; got nan`. `description`
  and `note` are not searched. A params file (`--params`, or a
  `parametric` set's run) with a non-finite number stops with `params file
  PATH: width is inf; a parameter must be a finite number`, before a run
  directory is created.
- A `manufacturability` check that names an unknown rule fails, and so does a
  `stability` check that sets `min_tip_angle_deg` without a positive
  `com_height`.
- A `spatial.json` whose `objects` or `features` is present but not a list
  (for example `null`) fails each check that reads it with the error
  `spatial.json has no object list: 'objects' is null` (or the feature
  equivalent). So does an entry of either list that is not a mapping, or an
  object without a string `label`, with an error naming the list and index
  (`spatial.json objects[2] is null, not an object`,
  `spatial.json objects[0] has no "label"`). A feature needs no particular
  key. `cadx bom`, `cadx render`, and `cadx shots` stop on the same
  message as a JSON error (exit 1, no traceback) before writing any output. A missing key
  means nothing was published.
- An `interference` pair that cannot be measured (unreadable STEP, kernel
  failure) fails the check; it is not counted as "no overlap".
- `report.md` prints the `error` of each failed check.

Allowed keys per check type. Every check also needs `id` and `type`, and may
carry the free-text annotations `description` and `note` (also allowed inside
selectors, `region`, and rule entries). "num" is a number (not a boolean);
"num?" and "list?" also accept `null`.

| `type` | Required | Optional | At least one of |
|---|---|---|---|
| `dimension`, `topology` | `target` (str) | `equals`, `min`, `max`, `tolerance` (num); `frame` (`world`, `part`) | `equals`, `min`, `max` |
| `clearance` | `between` (list of 2 str) | `equals`, `min`, `max`, `tolerance` (num); `method` (`aabb`, `exact`) | `equals`, `min`, `max` |
| `feature_count` | — | `equals`, `min`, `max`, `tolerance` (num); `kind` (str); `selector` (selector) | `equals`, `min`, `max` |
| `feature_dimension` | `property` (str) | `equals`, `min`, `max`, `tolerance` (num); `kind` (str); `selector` (selector) | `equals`, `min`, `max` |
| `feature_alignment` | `features` (list of 2 selectors) | `tolerance`, `diameter_tolerance` (num) | — |
| `interference` | — | `between` (list of at least 2), `tolerance` (num) | — |
| `center_of_mass` | — | `target` (str), `expected` (list), `region` (`min`, `max` lists), `tolerance` (num) | `expected`, `region` |
| `stability` | `support` (list) | `target` (str), `min_margin` (num), `com_height` (num?), `min_tip_angle_deg` (num) | — |
| `view_cone` | `apex` (point or reference), `axis` (list), `half_angle_deg` (num), `targets` (non-empty list) | `occluders` (list?) | — |
| `bend` | — | `count`, `angle`, `inside_radius`, `tolerance` (num); `direction` (`up`, `down`); `object` (str) | `count`, `angle`, `inside_radius`, `direction` |
| `manufacturability` | `rules` (non-empty list of rule entries) | `thickness` (num?), `material` (any), `object`, `kind` (str), `exclude_detected` (bool), `frame` (`flat`, `folded`), `blank_length`, `blank_width` (num?) | — |
| `parametric` | `params` (non-empty list of mappings), `checks` (non-empty list of checks) | `fail_on_range_violation` (bool) | — |

A selector takes `id`, `kind`, and `source_object` (all str). A
`manufacturability` rule entry takes `rule` (required), `min` (num?),
`factor` (num), and `severity` (`fail`, `warn`); a `min_flange` entry also
takes `blank_length` (num?). An entry whose `rule` is not a known rule is
reported by name and its other keys are not judged. `frame: folded` names the
default bounding-box frame. The keys of a parameter set are design
parameters and are not judged.

A `parametric` example:

```yaml
checks:
  - id: width_stackup
    type: parametric
    params:
      - {width: 38}
      - {width: 42}
    checks:
      - id: width_in_range
        type: dimension
        target: obj.plate.bbox.size.x
        min: 36
        max: 44
```

Each set overlays the parameters the run was executed with (ADR 0058): a
parameter the set does not name keeps the run's value from
`params.resolved.yaml`, and a set that names it overrides it. Mappings merge
key by key at any depth (ADR 0070): with run parameters
`motor: {kv: 900, poles: 14}`, the set `{motor: {kv: 1200}}` runs with
`motor: {kv: 1200, poles: 14}`. Any other value (a scalar, a list, `null`, or
a value of a different type) replaces the run's value whole, so a set states
a list in full. A set cannot remove a parameter, at any depth; removing one
would make the design fall back to its own default, which is what the overlay
prevents. The record's `base_params` holds that base, and each set's `params`
is the set as written; the merged parameters a set ran with are in its
`sweeps/<check id>/NNNN/params.resolved.yaml`. A run directory without a usable `params.resolved.yaml` runs each
set with its own parameters only and reports `base_params: null` with a
`warning`.

Each set re-runs the run's `source_snapshot.py` with the original design
directory on `sys.path`, so a design may import sibling modules (for example
`from _shared import box`). Without that file the check fails with
`design file not found: <run>/source_snapshot.py` before it creates or
deletes anything under the run directory; an earlier `sweeps/<check id>/`
is kept. The `<check id>` directory name is the id with
every character outside `[A-Za-z0-9._-]` replaced by `_`, so it always stays
inside `sweeps/`. A set whose design run fails records
`run_status` and an `errors` list of `{type, message}` from the worker; the
full traceback stays in that set's `diagnostics.json` under
`sweeps/<check id>/NNNN/`.

## Manufacturing package

`publish_flat` / `publish_sheet_metal` emit SendCutSend-clean DXF flat patterns
(with bend lines on a `bend` layer and a `bends.json` table), `publish_part_meta`
plus `cadx bom <run_dir>` produce a deterministic `bom.csv`/`bom.json`, and every
export record carries explicit millimeter units.

- **Feature tolerances / fits** — `publish_feature(..., tolerance={"fit": "H7",
  "nominal": 16.0})` attaches a fit or discrete deviations (`tol_plus`,
  `tol_minus`, `note`) to a feature; it rides into `spatial.json` on the feature
  record and is rolled up into a `tolerances` array in `bom.json`. Fit strings
  pass through verbatim (no ISO 286 table); STEP/DXF GD&T embedding is out of
  scope.

### Sheet-metal parts (`bend` / `bend_chain`)

A bent bracket is described once and yields a folded 3-D solid plus a single flat
blank. Holes and cutouts are placed in **flange-local** frames and unfolded into
the blank, so they reach the DXF cut layer, the folded solid, and the DFM
features together:

```python
from cadx.sheetmetal import bend
from cadx import publish_sheet_metal, mate
from build123d import Location

part = bend(40, 25, angle_deg=90, inside_radius=3, k_factor=0.44,
            thickness=3, width=30, direction="up",
            holes=[{"flange": 0, "u": 20, "v": 0, "diameter": 6}])  # round hole on flange 0
# A folded part is a normal placed/mated part (a clevis is folded sheet):
publish_sheet_metal("clevis", part,
                    mate=mate(to="base", kind="revolute",
                              anchor=Location((0, 0, 0)), target=Location((30, 0, 6)), angle=35))
```

A hole `u` runs from its flange's leading edge; `v` runs across the width from the
centreline. A hole that would straddle a bend line, or run off the blank, is a
clear error.

**Leg lengths, inside radius, and bend limits.** The flange lengths are
straight-leg lengths: each folded leg keeps its flat length and the bend is
added at the corner. The folded bend has the stated inside radius on its
inside surface and `inside_radius + t` outside (ADR 0075), so a single 90
degree bend folds to the bounding box
`(flange_a + inside_radius + t, width, flange_b + inside_radius + t)`. The
k-factor sets only the flat pattern: the developed length is
`sum(flanges) + sum(bend allowances)` with each allowance taken at the neutral
radius `inside_radius + k_factor * t`. The folded volume is therefore not the
blank volume; it is `t * width * (sum(flanges) + sum(radians(angle) *
(inside_radius + t/2)))` before holes. Folded parts from versions before ADR
0075 had their bends at the neutral radius: with the same inputs, each 90
degree corner now moves the next leg outward by `(0.5 - k_factor) * t` along
both axes (0.18 mm for t = 3, k = 0.44), while the flat pattern and
`bends.json` are unchanged. A bend is rejected unless `0 < angle_deg <= 180`,
`inside_radius >= 0`, `0 <= k_factor <= 1`, and the outside arc
`(inside_radius + t) * radians(angle_deg)` is at least 1e-4 mm (the kernel
cannot build a shorter one); the `ValueError` names the bend index and, for a
short arc, the smallest angle that works. An inside radius of 0 is a sharp
inside corner, and a 180 degree bend at radius 0 is a closed hem. A chain whose
legs overlap after folding, or whose folded solid is otherwise not valid,
raises `ValueError` instead of exporting a broken solid (ADR 0064, ADR 0075).

The k-factor is the neutral axis position as a fraction of the thickness,
measured from the inside face, so it lies between 0 and 1 (ADR 0082). A value
above 1 is usually a percentage (44 for 0.44) or the neutral-axis offset in mm
(1.32 for 0.44 on 3 mm stock); the error gives both conversions. A value above
0.5 is accepted with a `k_factor_unusual` warning in `diagnostics.json`
(also on `SheetMetalPart.warnings`): air bending gives about 0.3 to 0.5, and
a DIN 6935 correction factor is twice this k-factor (DIN 0.8 is 0.4 here).

**Coordinate frames.** The flat pattern is width-centred (`x in [0, developed]`,
`y in [-width/2, +width/2]`). The folded solid puts the base flange's lower fibre
on `z = 0`, the length along `+x`, and by default is extruded across its width to
`y in [-width, 0]` (to one side of `y = 0`, *not* centred). Pass
`center_width=True` to `bend` / `bend_chain` to shift only the folded solid to the
width-centred `y in [-width/2, +width/2]` frame. `placement` / `mate` move the
folded solid but never the flat pattern, bend table, or bend/hole features — those
stay in flat-pattern coordinates.

## Assemblies

Position parts in a shared frame with `publish(label, obj,
placement=Location(...))`, or state the mating intent and let the harness
derive the transform:

```python
publish("base", base, role="final")
publish("tower", tower,
        mate=mate(to="base", anchor=Location((0, 0, -15)), target=Location((20, 5, 3))))
# or, with build123d RigidJoints defined on the shapes:
publish("tower", tower, mate=mate(to="base", joint="plug", target_joint="socket"))
```

A mate frame (`anchor`, `target`) is a build123d `Location`, an `[x, y, z]`
sequence (a position), or a `{"position": [x, y, z], "orientation": [rx, ry,
rz]}` mapping, which on a real shape means `Location((x, y, z), (rx, ry,
rz))`: the rotation it states is applied and recorded (ADR 0088).

A placement position or orientation, a mate frame given as a sequence or
`{"position": ...}` mapping, and a synthetic publication's `bbox.min` and
`bbox.max` must each be three finite numbers (ADR 0072); a 2-component
vector is not padded with zero. A bad value in a part's own placement or
bounding box fails the run (`status: "error"`, exit 1) with a `ValueError`
in `diagnostics.json` `errors` that names the part and field. A bad mate
frame gives a `mate_failed` warning naming them and leaves the part
unplaced, like every other mate failure.

A placement must be one of three forms (ADR 0081): a build123d `Location`
(`Pos(x, y, z)`, `Location((x, y, z), (rx, ry, rz))`); a
`{"position": [x, y, z], "orientation": [rx, ry, rz]}` mapping with
`orientation` optional and no other key; or an `[x, y, z]` list or tuple.
A build123d shape takes only a `Location`; the mapping and sequence forms
place synthetic dict publications. Any other placement (`placement=5`,
`{"pos": ...}`, `{"position": ..., "rotation": ...}`), a sequence on a
shape, or a `Location` that `located()` rejects fails the run with a
`ValueError` naming the part and the value, and suggests the meant key for
an unknown mapping key. An empty shape with a placement is accepted
unchanged.

A dict publication is translated only: its `bbox` and its
`mass_properties.center_of_mass` move by the placement position (ADR 0087),
and its other keys are copied as written (`matrix_of_inertia` is about the
part centroid, so a translation does not change it). A center of mass that
is to be moved must be three finite numbers, or the run fails with a
`ValueError` naming `object '<label>' mass_properties.center_of_mass`. A
placement with a rotation (any orientation component above 1e-9
degrees, as a mapping or a `Location`) on dict geometry therefore fails the
run with a `ValueError` naming `object '<label>' placement orientation`
(ADR 0085); give the bbox already rotated with a position-only placement, or
publish a build123d shape. A mate on a dict child fails the same way, as a
`mate_failed` warning, when its anchor, its target, or its parent's placement
has a rotation.

Mates resolve to ordinary placements (chains allowed, any publish order), the
declared relationship is recorded on the spatial object, and cross-part checks
(`clearance`, `interference`, `feature_alignment`, `center_of_mass`,
`stability`) verify the assembled geometry. Multi-part runs additionally export
a combined `assembly.step`/`.stl`/`.glb` and render the whole assembly on the
contact sheet.

A mate poses the shape absolutely, so a transform baked into the shape itself
(`Pos(...) * shape`, `shape.move(...)`) is discarded by the mate. When that
happens the run emits a `placement_overridden_by_mate` warning naming the part
(the pose is unchanged — mate wins — the warning just makes the dropped own
transform visible). Use `placement=` for a hand-computed pose, or a `mate=`, but
do not bake a transform into a shape you also mate.

Kinematic kinds pose the mate about the target frame's local Z axis:
`kind="revolute"` (`angle` degrees), `kind="prismatic"` (`travel` mm), or
`kind="cylindrical"` (both), with optional `angle_range`/`travel_range` limits
that flag out-of-range poses. Feed the pose from `params` and sweep it with a
`parametric` check to verify the whole motion envelope:

```python
publish("lid", lid, mate=mate(to="box", kind="revolute",
        anchor=Location((0, -40, 0)), target=Location((0, 40, 20), (90, 0, 0)),
        angle=params.get("lid_angle", 0), angle_range=(0, 110)))
```

```yaml
- id: lid_swing_clear
  type: parametric
  params: [{lid_angle: 0}, {lid_angle: 55}, {lid_angle: 110}]
  checks:
    - id: no_collision
      type: interference
      tolerance: 0.001
```

Each kinematic mate records the resolved **world joint frame** — a world point on
the joint axis plus the world axis direction — at both configurations:
`mate.joint_world_zero` (joint value 0) and `mate.joint_world` (the posed value).
For a revolute the two coincide (rotation about the axis moves neither the point
nor the direction); for a prismatic the posed point slides `travel` along the
axis. A URDF generator reads a concrete point-on-axis directly instead of
reconstructing it from datums (the child-link `mate.origin` is `parent·target·anchor⁻¹`,
which is generally *not* on the axis). Rigid mates carry no joint frame.

## Materials (screenshot appearance)

Shaded renders (`cadx render`, `cadx shots`) color each part by its declared
appearance — looks only, no simulation. Declare it where the part is
published, or let BOM metadata imply it:

```python
publish("frame", frame, appearance="carbon_fiber")
publish("bolt", bolt, appearance="black_oxide")
publish("lens", lens, appearance="glass")          # translucent
publish("mount", mount, appearance="#ff8800")      # any hex color
publish_part_meta("plate", material="6061-T6 Aluminum")  # implies "aluminum"
```

Presets live in `cadx.materials.MATERIALS`: steel, stainless_steel, aluminum,
titanium, brass, copper, gold, zinc_plated, black_oxide,
anodized_black/red/blue, carbon_fiber (two-tone weave), glass (translucent),
rubber, and plastic_&lt;color&gt; variants. Undeclared parts cycle a distinct
default palette so bare assemblies still render with distinguishable parts;
unknown names fall back to the palette with an `appearance_unknown` warning in
the render manifest.

A `publish_part_meta(material=...)` string implies a preset by whole words,
not substrings, so "steel plate" is steel and "golden oak" or "absorber" imply
nothing. A filled polymer takes its base polymer's look ("glass-filled nylon"
and "GF30 nylon" are `plastic_white`), and "fiberglass" implies no preset, so
neither renders as translucent glass. See `cadx.materials._PART_META_HINTS`.

## Mass properties, density, and inertia

A declared `material` also implies **physics** (independent of appearance). A known
alloy name — via `publish(..., material="6061-T6")` or `publish_part_meta` — resolves
to a density from the built-in table in `cadx.density` (g/mm³: 6061-T6, 5052-H32, 304
stainless, 1018/mild steel, brass, ABS, PLA, PETG, Ti-6Al-4V), and each part's
`mass_properties` then carries `mass = volume × density` (grams). An explicit
`publish(..., density=<g/mm³>)` always overrides the table; an unknown material sets
`metadata.density_resolved = false` and guesses nothing. `metadata.density_source`
records whether a density was author-supplied (`"explicit"`) or looked up
(`"material:<name>"`).

**Density unit contract:** an explicit `density=` is in **g/mm³** — the unit every
emitted mass (grams) and mass-inertia (`g*mm^2`) label assumes. If yours is in a
different unit, declare it with `publish(..., density=..., density_unit="kg/mm^3")`:
the harness normalizes the stored density to g/mm³ (kg/mm³ × 1000) so labels stay
correct and records `metadata.density_unit_declared`. Accepted units are `"g/mm^3"`
(default) and `"kg/mm^3"`; an unknown string raises `ValueError` at `publish()`.

Inertia carries a **unit trap** worth stating plainly, so each tensor ships a
semantics record beside it:

- Per part, `mass_properties.matrix_of_inertia` is a **unit-density geometric** second
  moment in **mm⁵**, about the **part centroid**, in **world axes at the placed pose**
  (density is *not* applied; a rotated part shows world-axis off-diagonals). The
  sibling `matrix_of_inertia_semantics` states exactly this. To get a mass moment,
  multiply by density and convert units.
- Per assembly (≥1 qualifying part), `spatial.json` `assembly.inertia` aggregates the
  per-part tensors about the assembly center of mass by the parallel-axis theorem (no
  rotation needed — the parts are already in world axes). Its `units`/`density` fields
  are `g*mm^2` / `mass-weighted` when every part has a density, else `mm^5` /
  `unit (geometric)`, matching the `assembly.weighting` field.

**Robotics / URDF consumers:** three per-part inertia tensors ship
(`matrix_of_inertia`, `inertia_link_frame`, `inertia_link_frame_mass`) and it is a
trap to pick the wrong one — use `inertia_link_frame_mass` (body-frame,
mass-scaled, `g*mm^2`), whose `..._semantics.recommended_use` field says so inline.
See [docs/inertia-consumers.md](docs/inertia-consumers.md) for a worked
rotated-part example and the exact URDF `<inertial>` recipe.

Screenshot lighting is steerable per `cadx shots` invocation:
`--light camera` front-lights each view with its own camera (the one-flag fix
for dark side/rear views), and `--light X,Y,Z` sets an explicit direction —
slightly off the camera axis (e.g. `0.3,1,0.5` for the side view) gives a
softer look than pure front light, which maximizes specular on camera-facing
faces. The resolved light vector is recorded on every shot for
reproducibility; `cadx render` keeps the fixed legacy light so diagnostic
contact sheets stay comparable across runs.
