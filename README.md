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
  requirement check types listed below. ADRs 0001–0057 are implemented and
  merged.
- In progress: none. No ADR is active.
- Broken or missing: the `symmetry` and `visual` check types raise
  `ValueError` (specified, not implemented). Proposals are in `LOG.md`.

## Development

- Install (fjord has no `python3-venv`):
  `python3 -m pip install --user -e '.[cad,render,test]'`.
- Fast suite: `python3 -m pytest tests/test_<area>.py` for the files that
  cover the change. The repo has no slow-test marker yet, so there is no
  smaller whole-repo suite.
- Full suite (gate before merge): `python3 -m pytest tests/`. 356 tests, about
  11 minutes on an idle fjord (41 minutes when other jobs load the machine). Do
  not add `-q`: `addopts` in `pyproject.toml` already
  sets it, and a second one suppresses the `N passed` result line that makes
  the run readable as a gate.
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

If `build123d` is not installed, `cadx run` still starts and reports a clear
dependency error when the design source imports `build123d`.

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
`<label>.<ext>` and each check resolves `obj.<label>`.

`diagnostics.json` lists every export the run actually wrote; treat it as the
authoritative artifact index.

The harness is designed so text-only agents can reason from JSON and
multimodal agents can inspect the rendered contact sheet and shaded CAD image.

## Requirement check types

`requirements.yaml` drives autonomous convergence. `cadx evaluate` supports these
check `type`s:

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
  record adds `fallback_reason` and `objects_without_step`.
- `center_of_mass` — a part or assembly center of mass at a target point/region.
- `stability` — the projected center of mass lies inside a support polygon.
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
  not a published part fails the check with an `error`.
- `manufacturability` — laser/sheet DFM rules (min hole diameter, slot width,
  web, hole-to-edge, bend radius, hole-to-bend, min flange) parameterized by
  thickness. Each rule's limit is an absolute `min` (mm) or `factor * thickness`.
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
    `cylindrical_boss` and false-positive `hole_to_bend` / `hole_to_edge`; the
    inspector now suppresses that duplicate re-detection (marking the authored
    hole `confirmed_by_detection`), so `hole_to_bend` runs coherently on a
    hole-bearing bent part with no extra scoping. A check may also set
    `exclude_detected: true` to drop every auto-detected feature and gate only
    authored/published geometry.
- `parametric` — re-run the design across multiple parameter sets and aggregate
  ordinary sub-checks (tolerance/stack-up studies); see `cadx sweep`.

`symmetry` and `visual` are listed in the specification but are **not yet
implemented**; a design that uses them will get a clear `ValueError`. Any other
unknown `type` likewise raises a `ValueError` naming the type rather than silently
passing.

A check of a known type never aborts the evaluation and never passes without
comparing something:

- A malformed check (a missing key, a wrong shape, a feature without the
  property the check needs, a kernel error) fails alone with an `error`, and
  the other checks still evaluate. An entry with no `id` is reported as
  `check[<position>]`.
- Every check is validated against the key table below before it runs
  (ADR 0060). An unknown key (for example the typo `equal: 80`), a missing
  required key, a value of the wrong kind, or none of the "at least one of"
  keys fails that check with an `error` that names the key, suggests the
  closest allowed key, and lists the allowed keys. Sub-checks of a
  `parametric` check are validated before any set runs.
- A `manufacturability` check that names an unknown rule fails, and so does a
  `stability` check that sets `min_tip_angle_deg` without a positive
  `com_height`.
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
| `interference` | — | `between` (list), `tolerance` (num) | — |
| `center_of_mass` | — | `target` (str), `expected` (list), `region` (`min`, `max` lists), `tolerance` (num) | `expected`, `region` |
| `stability` | `support` (list) | `target` (str), `min_margin` (num), `com_height` (num?), `min_tip_angle_deg` (num) | — |
| `view_cone` | `apex` (point or reference), `axis` (list), `half_angle_deg` (num), `targets` (list) | `occluders` (list?) | — |
| `bend` | — | `count`, `angle`, `inside_radius`, `tolerance` (num); `direction` (`up`, `down`); `object` (str) | — |
| `manufacturability` | — | `rules` (list of rule entries), `thickness` (num?), `material` (any), `object`, `kind` (str), `exclude_detected` (bool), `frame` (`flat`, `folded`), `blank_length`, `blank_width` (num?) | — |
| `parametric` | `params` (list of mappings) | `checks` (list of checks), `fail_on_range_violation` (bool) | — |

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
`params.resolved.yaml`, and a set that names it overrides it (a shallow merge).
The record's `base_params` holds that base, and each set's `params` is the set
as written. A run directory without a usable `params.resolved.yaml` runs each
set with its own parameters only and reports `base_params: null` with a
`warning`.

Each set re-runs the run's `source_snapshot.py` with the original design
directory on `sys.path`, so a design may import sibling modules (for example
`from _shared import box`). The `<check id>` directory name is the id with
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
