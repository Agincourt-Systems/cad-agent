# LOG

## 2026-06-09

- Read `/home/orb/code/AGENTS.md`; no repo-local `AGENTS.md` existed because
  `/home/orb/code/cad-agent` was absent.
- Created `/home/orb/code/cad-agent` and initialized a git repository.
- Starting with ADR-backed, red-green TDD for the first CLI harness feature.
- Confirmed red state: 3 tests failed because the `cadx` package did not yet
  exist.
- Implemented the ADR 0001 MVP harness and confirmed the focused remote suite
  passes: `3 passed in 0.48s`.
- Pushed `master` and `codex/adr-0001-agentic-harness-contract` to
  `git@github.com:torchhound/cad-agent.git` after the user configured the
  remote.
- Started ADR 0002 on `codex/adr-0002-build123d-integration`.
- Installed `cad-agent` with `[cad,render,test]` into the Python 3.10 user site
  on `fjord`; `python3-venv` was unavailable.
- Confirmed ADR 0002 red state: real `build123d` exports existed, but
  `cadx run` did not write `spatial.json` immediately.
- Implemented runtime metadata and immediate spatial inspection for successful
  runs; full focused suite passed with `4 passed`.
- Merged ADR 0002 into `master` with a fast-forward merge and pushed
  `master` plus the preserved feature branch.
- Started ADR 0003 on `codex/adr-0003-real-view-rendering`.
- Confirmed ADR 0003 red state: `cadx render` had no render manifest, then no
  section artifacts after projection rendering was added.
- Implemented STEP-backed ISO/top/front/right SVG projections, XY/XZ/YZ section
  SVG projections, and `views/render_manifest.json`; full suite passed with
  `5 passed`.
- Started ADR 0004 on `codex/adr-0004-end-to-end-loop`.
- Confirmed ADR 0004 red state: the real agent-loop test failed because
  `cadx evaluate` did not return `report_path` or write `report.md`.
- Implemented evaluation reports that summarize failed checks and list existing
  spatial, checks, contact sheet, and render manifest artifacts; full suite
  passed with `6 passed`.
- Started ADR 0005 on `codex/adr-0005-isolated-execution-worker`.
- Confirmed ADR 0005 red state: design stdout polluted CLI JSON, and
  `cadx run` had no timeout option for hanging designs.
- Implemented `cadx.worker`, subprocess execution, stdout/stderr capture, and
  timeout diagnostics; full suite passed with `8 passed`.
- Started ADR 0006 on `codex/adr-0006-richer-requirement-checks`.
- Confirmed ADR 0006 red state: range dimensions required `equals`, and
  `topology`/`clearance` checks were unsupported.
- Implemented dimension ranges, topology target checks, and AABB clearance
  checks; full suite passed with `10 passed`.
- Started ADR 0007 on `codex/adr-0007-automatic-feature-detection`.
- Confirmed ADR 0007 red state: a real plate with two cylindrical cutouts
  produced zero detected features without explicit `publish_feature()` calls.
- Implemented STEP-backed cylindrical-hole detection in inspection; full suite
  passed with `11 passed`.
- Started ADR 0008 on `codex/adr-0008-loop-orchestration`.
- Confirmed ADR 0008 red state: `cadx loop` was not a recognized command.
- Implemented bounded loop orchestration around run/render/evaluate plus an
  external trusted agent command; full suite passed with `13 passed`.
- Started ADR 0009 on `codex/adr-0009-exact-geometric-clearance`.
- Confirmed ADR 0009 red state: `method: exact` clearance still used AABB
  behavior and reported `0` for diagonally separated cylinders.
- Implemented STEP-backed exact BREP clearance using `Shape.distance()`; full
  suite passed with `15 passed`.
- Started ADR 0010 on `codex/adr-0010-richer-feature-detection`.
- Confirmed ADR 0010 red state: richer automatic feature kinds were absent.
- Implemented planar datum, cylindrical boss, and simple obround slot detection;
  full suite passed with `16 passed`.
- Started ADR 0011 on `codex/adr-0011-shaded-raster-rendering`.
- Confirmed ADR 0011 red state: render manifests had no shaded raster artifact.
- VTK offscreen rendering aborted without an X server, so implemented a
  headless software STL rasterizer that writes `views/shaded_iso.png`.
- Generated `docs/images/cad-output.png` from real CAD output and added it to
  the README; full suite passed with `17 passed`.

## 2026-06-09 — overnight session (Claude)

- Read `AGENTS.md`, `README.md`, `LESSONS.md`, `LOG.md`, `MEMORY.md`, and
  `docs/` to take over from the prior Codex sessions; confirmed the full suite
  still passes with 17 tests.
- Smoke-tested every CLI command against real `build123d` in a scratch
  directory. `init`, `run`, `inspect`, `render`, `compare`, and `loop` all
  executed, but the `cadx init` starter project failed its own starter
  requirements: `mount_holes` observed 4 cylindrical holes on a 2-hole plate
  because automatic STEP detection (ADR 0007) re-detected the two explicitly
  published features.
- Corrected stale `docs/coverage.md` known-gap entries that ADRs 0005, 0007,
  0009, 0010, and 0011 had already closed (runtime-error test, automatic
  detection, exact clearance, shaded raster rendering) and re-dated the
  closing rationale from ADR 0004 to ADR 0011.
- Started ADR 0012 on `claude/adr-0012-feature-deduplication`.
- Confirmed ADR 0012 red state: the `cadx init` starter project failed its
  own `mount_holes` check because explicit publications and automatic STEP
  detection each reported the same two holes.
- Implemented kind/size/axis-aware deduplication of detected features against
  explicit publications in `inspect_run`, with `confirmed_by_detection`
  marking on corroborated publications; full suite passed with `19 passed`
  and a live `cadx init` → `cadx loop` smoke test converged in one iteration.

## 2026-06-23 — sheet-metal / SendCutSend track (Claude)

- Read `docs/ca-sheet-metal-fixes.md`: nine deficiencies (D1–D9) for a
  laser-cut sheet-metal → SendCutSend workflow. Mapped them to eight ADRs
  (0013–0020) and confirmed implementation order
  `0013 → 0014 → 0015 → 0016 → 0017 → 0018 → 0019 → 0020`.
- Ran a design pass that drafted each ADR + its red tests + an implementation
  plan in parallel, then reconciled the shared machine contract (export-record
  vocabulary, new `spatial.json`/`checks.json` keys, registry signatures) into
  `scratchpad/design/CONTRACT.md` so the sequential implementation never
  regresses an earlier ADR. Confirmed `build123d 0.10.0` already ships
  `ExportDXF`/`ExportSVG` (the spec's 0.11 note is moot) and `ezdxf 1.4.4` is
  available for DXF parsing in tests.
- Started ADR 0013 on `claude/adr-0013-dxf-flat-pattern-export`.
- Confirmed ADR 0013 red state: `from cadx import publish_flat` raised
  `ImportError`, and no `format=="dxf"` export records or `units` keys existed.
- Implemented `publish_flat` + a `_FLATS` registry channel, a shared `_write_dxf`
  writer, `_flatten_to_xy` plane-localization (works around `ExportDXF` silently
  dropping off-XY-plane geometry), an auto-flatten volume-invariant prism
  detector, and `unit=Unit.MM` + `units:"mm"` on every export record (D9).
  Updated the ADR 0002 integration test for the intentionally extended export
  contract (`{step,stl,glb,dxf}`). Full suite passed with `34 passed`.
- Adversarial review of the ADR 0013 diff drove three fixes before merge: a
  planarity guard so a non-planar `publish_flat` profile degrades to a
  `flat_export_failed` warning instead of a silently-degenerate DXF, an
  arc-aware closed-loop test for fillet-cornered outlines, and a silent skip of
  auto-flatten for non-solid (`result` sketch) publications. Merged ADR 0013 to
  `master` (`37 passed`) and preserved the branch.
- Started ADR 0014 on `claude/adr-0014-assembly-placement`.
- Confirmed ADR 0014 red state: `publish` ignored `placement` and
  `feature_alignment`/`interference` were unsupported check types.
- Implemented `publish(..., placement=Location)` applied through a shared
  `runner._placed_object` helper (reused by ADR 0015), placement recorded on
  spatial objects, and `feature_alignment` + `interference` evaluate checks.
  Discovered and fixed a cross-ADR bug: ADR 0012's radial dedup collapsed
  coaxial holes from two *stacked* plates into one, deleting plate B's holes;
  guarded `_is_duplicate` so features on different `source_object`s never merge.
  Also made `feature_alignment` pair the best-aligned holes (build123d STEP face
  order is not translation-invariant). Full suite passed with `46 passed`.
- Reviewed ADR 0014; fixed `interference`/`feature_alignment` to return
  descriptive errors instead of `KeyError`/vacuous self-pass on bad selectors.
  Merged ADR 0014 to `master` (`48 passed`), branch preserved.
- Started ADR 0015 on `claude/adr-0015-center-of-mass`.
- Confirmed ADR 0015 red state: no `center_of_mass`/`matrix_of_inertia` in
  `mass_properties`, no `assembly` key, `center_of_mass`/`stability` unsupported.
- Implemented `runner._mass_properties` (center of mass + inertia on the placed
  object), `inspector._assembly_center_of_mass` (mass- or volume-weighted), and
  `center_of_mass` + `stability` evaluate checks (convex-hull support polygon,
  signed margin, tip angle). Review-driven fixes: mixed-density assemblies weight
  by volume (no unit-inconsistent hybrid), degenerate-support and kernel-free
  paths tested, `center_of_mass` target defaults to `assembly`. Merged ADR 0015
  to `master` with `60 passed`.
- Started ADR 0016 on `claude/adr-0016-sheet-metal-bend`.
- Confirmed ADR 0016 red state: no `cadx.sheetmetal` module and no `bend` check.
- Implemented `sheetmetal.bend()` (developed length via K-factor, two-box folded
  envelope, flat profile, bend lines), `publish_sheet_metal`, a sheet-metal DXF
  export reusing ADR 0013's `_write_dxf` with a `bend` layer, an aggregated
  `bends.json` bend table, and a `bend` evaluate check. Review found and fixed a
  multi-part `bends.json` clobber (now one aggregated table, label-tagged rows)
  and a `direction="down"` envelope discrepancy; added input validation. Merged
  ADR 0016 to `master` with `69 passed`.
- Started ADR 0017 on `claude/adr-0017-bom`.
- Confirmed ADR 0017 red state: no `publish_part_meta` and no `bom` subcommand.
- Implemented `publish_part_meta` (recorded into `diagnostics["part_meta"]` in
  all three envelopes), a `cadx bom` subcommand, and `src/cadx/bom.py` writing
  deterministic `bom.csv`/`bom.json` grouped by vendor with totals. Review-driven
  fixes: keep an explicit `qty=0`, record the true flat-pattern `area_mm2` on DXF
  exports so a bent part quotes on its unfolded area (not the folded flange), warn
  on orphan part metadata, and stabilize totals to float. Merged ADR 0017 to
  `master` with `76 passed`.
- Started ADR 0018 on `claude/adr-0018-dfm`.
- Confirmed ADR 0018 red state: `manufacturability` raised `unsupported check
  type`.
- Implemented a pure-python `src/cadx/dfm.py` engine (min_hole_diameter,
  min_slot_width, hole_to_edge, min_web, min_bend_radius, hole_to_bend) routed
  from `evaluate.py`. Review found two rule-math blockers, both fixed: hole_to_edge
  derived the thickness axis from the feature axis (wrong for detected slots,
  whose axis is the elongation direction) — now from the owning bbox with per-axis
  slot half-extents; and min_web paired two unsourced features (`None == None`).
  Merged ADR 0018 to `master` with `87 passed`.
- Started ADR 0019 on `claude/adr-0019-contact-sheet`.
- Confirmed ADR 0019 red state: the contact-sheet ISO panel was a placeholder
  rectangle (~0.06 non-white) and the manifest had no `contact_panels` key.
- Implemented embedding the real `views/shaded_iso.png` raster into the ISO panel
  (no headless SVG rasterizer, so ortho/section panels keep placeholders) and a
  `contact_panels` manifest record per panel. Merged ADR 0019 to `master` with
  `90 passed`.
- Started ADR 0020 on `claude/adr-0020-parametric`.
- Confirmed ADR 0020 red state: `parametric` raised `unsupported check type` and
  `cadx sweep` was unrecognized.
- Implemented a `parametric` check that re-runs the design's `source_snapshot.py`
  across parameter sets into `sweeps/<id>/NNNN` and aggregates sub-checks, an
  additive `timeout` keyword threaded through `_evaluate_check`/`evaluate_run`, a
  `cadx sweep` subcommand, and a README "Requirement check types" section naming
  `symmetry`/`visual` as unsupported. Review confirmed signature back-compat,
  determinism, report rendering, and timeout end-to-end with no blockers. Merged
  ADR 0020 to `master` with `96 passed`.
- All nine sheet-metal deficiencies (D1-D9) are now implemented across ADRs
  0013-0020.
- Ran a holistic acceptance review (acceptance vs spec, machine-contract
  stability, AGENTS.md compliance, end-to-end SendCutSend smoke). Verdict:
  go-with-fixes, zero blockers. Two should-fix items from the end-to-end view
  became ADR 0021 on `claude/adr-0021-assembly-robustness`:
  (1) `_assembly_center_of_mass` only aggregated `role="part"`, silently dropping
  the idiomatic `role="final"` base part from the assembly CoM (skewing
  stability/CoG checks) — now aggregates all physical roles, excluding only a
  fixture/reference denylist; (2) a mistyped `dimension`/`topology` target raised
  an uncaught `KeyError` aborting the whole evaluate — now degrades to a graceful
  failed check. Red state confirmed, fixed, merged with `98 passed`.

## 2026-07-02

- Ran a full-repository bug review (all 13 `src/cadx` modules). Confirmed by
  direct reproduction that the evaluator still crashed on four
  plausible-authoring-error shapes ADR 0021's resolution guard did not cover
  (non-scalar targets, `None` topology counts, `feature_dimension` on a missing
  property, exact clearance without STEP exports, plus a narrow CoM-resolver
  except clause), that `cadx loop` dropped `--timeout-seconds` on the evaluate
  leg, and that one unreadable STEP export aborted `inspect`/`render` — in the
  worker this converted a successful build into a failed run. Lesser
  findings (exit-code inconsistency for `evaluate`, duplicate publish labels,
  `next_run_dir` race, ASCII-STL sniffing, sweep-id path safety) recorded in
  the review conversation for future ADRs.
- Started ADR 0022 on `claude/adr-0022-graceful-evaluation`. Red state
  confirmed: all 8 new tests failed as predicted. Notable: `import_step` on
  garbage returns an *empty* shape (OCCT parse error on stdout, no exception),
  so the ingestion guards treat a faceless import as a failure too.
- Implemented value-side graceful degradation in `evaluate.py` (merging the
  duplicate `_check_dimension`/`_check_topology` into `_check_scalar_target`),
  the loop timeout passthrough, and per-export STEP guards in
  `inspector.py`/`renderer.py` with agent-visible `warnings` in `spatial.json`
  and `render_manifest.json`. Full suite `106 passed` (98 + 8 new), merged to
  `master`.

## 2026-07-03

- Assessed assembly capability on request: placement frame (ADR 0014),
  cross-part checks, and assembly CoM are solid; gaps were no combined
  assembly artifact, first-part-only rendering, and no joint/mate solver.
- Started ADR 0023 on `claude/adr-0023-assembly-rendering` for the first two
  gaps. Kernel probe confirmed `Compound(children=[...])` bakes placements and
  round-trips STEP with one solid per part. Red state confirmed: 5 of 6 new
  tests failed (the single-part non-regression pin is green-before by design).
- Implemented `runner._export_assembly` (combined `assembly.step/stl/glb`,
  records flagged `assembly: true`, emitted for >=2 real published shapes,
  `assembly_export_skipped` warning on a label collision), worker wiring,
  inspector exclusion of the flagged export from feature detection, renderer
  preference for the assembly artifact in projections and the shaded raster,
  and a union-bbox `_summary_line`/`_bounds_union` contact-sheet summary.
- Verified end-to-end on a demo base+tower design: shaded iso and contact
  sheet show both placed parts, summary reports the assembly union bbox, and
  planar-datum features stayed undoubled. Full suite `112 passed` (106 + 6
  new), merged to `master`. Joint-driven placement remains the next big
  assembly ADR if wanted.
- Started ADR 0024 on `claude/adr-0024-joint-driven-placement`: declarative
  mates. Kernel probe first: `target * anchor.inverse()` exactly reproduces
  `RigidJoint.connect_to` placement, so `mate()` resolves to the existing
  `placement` field and no downstream stage changes. Red state confirmed
  (7 new tests failed; `publish` rejected the `mate` keyword).
- Implemented `mate(to, anchor/target | joint/target_joint)` exported from
  `cadx`, `publish(mate=...)` (mutually exclusive with `placement`),
  `runner._resolve_mates` (fixpoint chain resolution; `mate_unresolved` /
  `mate_failed` warnings for unknown targets, unplaced parents, bad joints,
  and cycles), a JSON-safe `mate` record on spatial objects, and a README
  Assemblies section. Added an unplaced-parent guard beyond the ADR list so a
  child never silently mates against the origin.
- Verified end-to-end: three-part demo (joints + chained explicit frames)
  places tower at (20,5,18) and cap at (20,5,35) with the cap seated exactly
  on the tower top; shaded assembly render confirms. Full suite `119 passed`
  (112 + 7 new), merged to `master`.
- Started ADR 0025 on `claude/adr-0025-kinematic-joints`: kinematic joint
  types. Probe first: pose composes as one Location
  (`parent * target * Location((0,0,travel),(0,0,angle)) * anchor^-1`, axis =
  target frame local Z); b3d `RevoluteJoint` exposes only `relative_axis` (no
  angle-zero reference), so native kinematic-joint consumption is deferred.
  Red state confirmed: 7 new tests failed (`mate()` rejected `kind`).
- Implemented `mate(kind="revolute"|"prismatic"|"cylindrical", angle=,
  travel=, angle_range=, travel_range=)` with design-time validation of
  foreign pose args, pose math in `_mate_placement` (synthetic dicts support
  prismatic; revolute on a dict degrades to `mate_failed`),
  `mate_out_of_range` warnings that still place the requested pose, and pose
  fields on the spatial mate record (rigid records byte-identical). Zero
  evaluator changes: motion envelopes are ADR 0020 parametric sweeps over a
  params-driven pose — pinned by the flagship interference-sweep test and a
  README recipe.
- Verified end-to-end on a post/wall/arm demo: renders at 0/90 deg show the
  arm clear then colliding, with the out-of-range warning emitted at 90 deg
  against a declared 75 deg limit. Full suite `131 passed` (124 + 7 new),
  merged to `master`.
- Replaced the README hero screenshot (single slotted plate) with a shaded
  render of a four-part mated assembly (base, tower, revolute-posed swing arm
  at -35 deg, pivot boss) produced by the ADR 0024/0025 mate API, so the
  first image shows current capability.

## ADR 0026 — multi-view shaded screenshots (`cadx shots`)

- The shaded rasterizer was isometric-only (`_project_iso` hard-coded), so
  the one real headless raster always showed a single angle. Downstream
  (the `chupacabra-configuration` airframe README) that meant the wing
  planform and fin profile were invisible, and a throwaway per-repo
  screenshot script was written to render orthographic views from
  `assembly.stl`. Generalised that into cadx.
- `_render_stl_shaded` gained a `project` parameter (default `_project_iso`,
  so `render` output is byte-stable); added `_orthographic_projector` +
  a `SHADED_CAMERAS` registry (`iso`/`top`/`side`/`front`/`rear`) and a new
  `render_shots` + `cadx shots <run_dir> [--views ...] [--out DIR]` command.
  Multi-part runs shoot the combined `assembly.stl` via `_primary_export`,
  like `render`.
- TDD (`tests/test_multi_view_shots.py`): the behavioural test renders a
  plate wide in Y / thin in Z and asserts the `top` view's content is
  proportionally taller than the `side` view's — proving the projection,
  not just the filename, changed. Red→green; full suite green, legacy
  `render` path untouched.
- Verified on the real airframe: `top` = wing planform, `side` = fin
  profile, `front` = circular body with the cruciform/wing cross.
- Started ADR 0027 on `claude/adr-0027-render-materials`: appearance-only
  materials for shaded renders (user request: carbon fiber, steel, aluminum,
  fasteners, optics — no simulation). Noted the concurrent ADR 0026 (`cadx
  shots`) landed first and integrated with it rather than duplicating.
  Red state confirmed: 9 new tests failed (no `cadx.materials`, all-blue
  renders).
- Implemented `cadx.materials` (preset table with metals, black_oxide,
  anodized finishes, carbon_fiber two-tone, translucent glass, plastics; hex
  literals; `DEFAULT_PALETTE` whose first entry preserves the legacy blue
  formula; part_meta substring mapping), a per-part composite rasterizer path
  (`_shaded_batches` + `_render_shaded` with Blinn-style specular, centroid
  two-tone hash, alpha compositing) feeding both `render` and `shots`, with
  `parts` appearance records and `appearance_unknown` warnings in the
  manifest/payload. `_render_stl_shaded` stayed byte-stable as a one-batch
  legacy wrapper; pinned ADR 0011/0023/0026 contracts unchanged.
- Visual verify on a camera-module showcase caught navy outline striping on
  cylinder flanks; presets gained darkened per-material `outline` colors
  (legacy/palette/hex keep (32,54,72) for byte-stability). Full suite `149 passed` (140 + 9 new),
  merged to `master`.
- Added the ADR 0027 materials showcase render (aluminum/carbon/steel/glass/
  black-oxide/brass camera module) to the README as a second hero image
  alongside the mated-assembly screenshot.
- Started ADR 0028 on `claude/adr-0028-shot-lighting`: configurable light
  direction for `cadx shots` (the ADR 0027 side views were ambient-dark under
  the fixed ADR 0011 light). Red state: 4 of 5 new tests failed (the
  invalid-spec test was green-before via argparse's own rejection, noted in
  the AAR).
- Implemented `DEFAULT_LIGHT`, a `light` parameter through `_render_shaded`,
  `_resolve_shot_light` (`"camera"` = per-view front light, `"X,Y,Z"`
  explicit, fail-fast on garbage), `cadx shots --light`, and per-shot
  recorded light vectors in the payload. Default path byte-stable (pinned);
  `render`/contact sheet deliberately unchanged. Visual verify on the
  materials showcase: default side view murky, `--light camera` legible;
  documented the off-axis soft-light recipe since pure front light maximizes
  specular on camera-facing faces. Full suite `154 passed` (149 + 5 new),
  merged to `master`.


## 2026-07-05 — ADR 0029: cadx publish (apexmesh export)

apexmesh (../apexmesh) is now the pipeline hub (its design-v2.md); `cadx
publish <run_dir> --project <name>` exports a run dir: a `cadx` run record
(external_ref `<project-dir>:<run-number>`, status mirroring diagnostics
errors, check counts as metrics), source_snapshot.py + params.resolved.yaml
as lineage inputs, every recorded STEP/STL/GLB/DXF export plus checks/
diagnostics/spatial/bom/report/views as outputs, and bom.json rows mapped
into apexmesh parts (declared part_number wins) with a revision named after
the run number under a `<PROJECT>-ASSY` assembly. Pure plan layer + fake
client execution tests (12); apexmesh-client optional lazy import;
republish refuses without --force; 409 revision conflicts reuse the
existing revision. Suite 154 → 166 green. Live end-to-end validation rides
apexmesh ADR-0018 (chupacabra backfill).


## 2026-07-21 — ADRs 0030–0039: downstream arm deficiency fixes (D-001…D-015)

The downstream robot-arm project's Phase-0 capability probe filed 15
deficiencies against cadx (`docs/specs/arm-deficiencies.md`, committed today
with the docs/specs/ restructure). All fixable items shipped as ten ADRs in
four parallel tracks, each implemented by an Opus subagent in an isolated
worktree (ADR-first red-green TDD, stacked `opus/adr-NNNN-*` branches),
reviewed by Fable, rebased onto master in sequence, full suite green at
every merge gate:

- **Packaging/CLI (0030–0031)**: capped `build123d>=0.10,<0.11` (0.11 makes
  interference silently pass on overlaps and crashes assembly render —
  D-001; adoption of 0.11 deferred to a future ADR), declared `ezdxf` in the
  test extra (D-002); top-level CLI handler turns escaped exceptions into
  `{"status":"error"}` JSON on stdout + traceback on stderr + exit 1
  (D-010); README now documents the real `--artifact-root` layout, implicit
  inspect-in-run, and the variable export set (D-011/012/015). Review fix by
  Fable: the new packaging guard tests' own imports (`packaging`, `tomli`)
  declared in the test extra — the same D-002 class they guard against.
- **Sheet metal (0032–0034)**: `bend_chain()` generalizes `bend()` to
  ordered flange/bend chains — U-channel/clevis parts are now ONE blank with
  N bend lines and no double-counted web (D-003); `publish_sheet_metal`
  emits each bend as a `kind="bend"` spatial feature so the
  `min_bend_radius`/`hole_to_bend` DFM rules finally bind on the real bend
  flow (D-004); the folded solid is now a constant-thickness ribbon swept
  along the neutral centreline (straights + annular sectors at rho =
  R + K·t), so folded volume equals the conserved blank volume exactly by
  Pappus — the ~4.9% bend-region deficit is gone (D-005).
- **Mass properties (0035–0037)**: new `cadx.density` material→density
  table (g/mm³, whole-token matching so "plastic" never resolves to "PLA");
  a declared known material now implies density and per-part
  `mass_properties.mass`, with `density_source` provenance and explicit
  `density=` always winning (D-008); `spatial["assembly"]` gains an
  `inertia` block — parallel-axis aggregate about the assembly CoM, g·mm²
  when every part has density, mm⁵ geometric otherwise, mirroring the CoM
  `weighting` degradation (D-006); every `matrix_of_inertia` now carries a
  sibling `matrix_of_inertia_semantics` record naming the mm⁵/unit-density/
  world-axes/about-centroid trap instead of leaving it implicit (D-007).
- **Kinematics/exports (0038–0039)**: resolved mates now export their
  defining `anchor`/`target` frames, world-frame joint `axis` (kinematic
  kinds), and zero-pose `origin` (`parent * target * anchor⁻¹`) so a URDF
  generator needs no side-channel record (D-013); root/unmated parts get an
  explicit identity placement while declared-but-unresolved mates keep the
  absence signal (D-014); the `parametric` check accepts opt-in
  `fail_on_range_violation` turning `mate_out_of_range` warnings into set
  failures (D-009).

Suite 166 → 201 green (+35 tests). Not addressed by design: D-005 mass
correction workaround is superseded by the real fix; the D-001 build123d
0.11 API adoption is a recorded follow-up ADR. All ten feature branches
preserved and pushed.

## 2026-07-21 — ADRs 0040–0050: second arm deficiency round (D-016…D-026)

The downstream robot-arm project verified all fifteen Phase-0 fixes and
filed eleven new entries (D-016…D-026) from its Phase-3 part-modeling work.
Same protocol as the first round: four parallel Opus subagent tracks in
isolated worktrees (pre-assigned ADR numbers, file-ownership boundaries,
`PYTHONPATH="$PWD/src"` guard against the editable-install trap), Fable
review of every diff, sequential rebase onto master with a full-suite gate
before each fast-forward merge (A → B → C → D), plus one coordinator knit
ADR by Fable at the end. Zero test failures at any gate; the one worktree
conflict (worker.py, two tracks extending the same call sequence) resolved
by keeping both changes.

- **Sheet-metal API (0040–0042, track A)**: `bend_chain`/`bend` accept
  `holes=[...]` in flange-local frames (`flange`, `u`, `v`; round `diameter`
  or rectangular `length`/`width`); one unfold feeds the DXF cut layer, a
  boolean subtraction from the folded solid, and flat-frame
  `kind="cylindrical_hole"`/`"cutout"` spatial features, so the cut file,
  the DFM rules, and the mass all carry the same holes; folded volume ==
  developed − hole material exactly; bend-straddling or off-blank holes are
  clear `ValueError`s (D-019). `publish_sheet_metal` accepts
  `placement`/`mate` with `publish()`'s exact contract — a clevis can
  finally be a revolute-mate child through the public API; flat pattern,
  bends.json, and bend/hole features stay in the flat-pattern frame
  (D-020). The folded solid's `y in [-width, 0]` extrusion frame is now
  documented and pinned by tests, with opt-in `center_width=True` (D-024).
- **Sheet DFM (0043–0044, track B)**: new `min_flange` rule checks every
  developed-strip segment (outer legs and interior webs) against a
  `4.0*t` default (D-022); the `min_bend_radius` `1.0*t` floor is kept
  deliberately conservative — a fab house's verified tighter radius (e.g.
  SendCutSend 0.81 mm on 2.29 mm 5052) opts in via explicit `min`, pinned
  by test, never silently weakened (D-021); folded bend arcs no longer
  masquerade as phantom `slot` features — the discriminator is concentric
  same-axis-line partial cylinders at different radii (a real obround
  slot's ends are equal-radius on displaced axes), corroborated against
  the published bend table; `hole_to_edge` gains `frame: flat` so it runs
  coherently with `hole_to_bend` on bent parts (D-023).
- **Materials/aggregates (0045–0046, track C)**: a declared material that
  resolves to no density (and no explicit `density=`) now emits a
  structured `material_unresolved` warning in diagnostics — a massless
  link can no longer ship silently past a warnings-watching gate (D-016);
  the `assembly` block is self-describing about role filtering
  (`included_roles` + `excluded` `{label, role}` list) and a new
  `assembly_options(include_roles=[...])` declaration opts fixtures into
  mass/CoM/inertia consistently (D-026).
- **Frames/checks (0047–0049, track D)**: `inertia_link_frame` (+
  `_semantics`, + mass-scaled g·mm² variant when density resolved) emits
  the tensor rotated into the part's body frame `Rᵀ·I·R`, with R extracted
  via build123d itself so the Euler convention cannot drift (D-017); mate
  records gain `origin_in_parent`/`axis_in_parent` (rotation-only on the
  axis vector; root-parented == world, pinned) for direct URDF `<origin>`/
  `<axis>` consumption (D-018); dimension checks accept `frame: part`
  backed by a new `bbox_local` measured from the unplaced solid — a
  revolute-posed 60 mm platform reads 60.0, not the 84.85 world-AABB
  artifact (D-025).
- **Self-describing blank (0050, Fable knit)**: tracks A and B each shipped
  complete but left the same residual — DFM facts about the flat blank had
  to be passed explicitly because `spatial.json` never recorded them.
  `publish_sheet_metal` now serializes a `sheet` metadata block
  (`blank_length`/`blank_width`/`thickness`); `min_flange`, `frame: flat`
  `hole_to_edge`, and `_resolve_thickness` fall back to it (explicit
  parameters always win). This also retires the ADR 0033 thickness trap:
  the folded bbox minimum is the strip WIDTH on most folded parts, and is
  now the last resort instead of the first fallback.

Suite 201 → 259 green (+58 tests; 254 from the four tracks, 5 from the
knit). Review notes: Opus handled all four tracks with no rescues; my
integration work was the worker.py conflict resolution, the
spec-file-conflict protocol (agent snapshots predated the canonical
D-016…D-026 spec commit — one track re-authored entries locally and was
told mid-flight to drop them; all rebased clean), and ADR 0050. Residuals
recorded honestly in AARs: wrapped (bend-straddling) cutouts unsupported;
flat-frame projection of auto-detected folded-frame holes; Track D AARs
await a downstream URDF consumption cycle.
## 2026-07-24 — ADRs 0051–0057: third arm deficiency round (D-027…D-034)

The downstream robot-arm project filed its Phase-6 rollup: 8 open items,
all MINOR. D-030 (URDF serializer) is their own Phase-5 layer by design.
We fixed the other seven as ADRs 0051–0057, in four parallel Opus agent
tracks on isolated worktrees, with strict red-green TDD per ADR.

- **ADR 0051 (D-029)** — `opus/adr-0051-detected-feature-dedup`. STEP
  auto-detection re-observed `holes=`-authored bores in the folded frame
  (usually as `cylindrical_boss`) and false-positived `hole_to_bend` /
  `hole_to_edge`. Fix: suppress the re-detection at feature-merge time,
  gated on the part having published bends AND authored holes AND a
  radius match within 0.05 mm; the authored hole still gets
  `confirmed_by_detection`. Escape hatch: `exclude_detected: true` on
  manufacturability checks. `hole_to_bend` now has a provable green path
  on hole-bearing bent parts.
- **ADR 0052 (D-027)** — `opus/adr-0052-view-cone-check`. New
  `view_cone` check: apex (point or `obj.<label>.center` reference),
  axis, `half_angle_deg`, targets tested by 9 bbox points (8 corners +
  center, all must pass), optional `occluders` via segment-vs-AABB slab
  test that errs toward over-reporting occlusion. Malformed config fails
  the check loudly.
- **ADR 0053 (D-028)** — `opus/adr-0053-mate-placement-conflict-warning`.
  A mate poses with `located()`, which discards the shape's own
  `.location`. Now emits a `placement_overridden_by_mate` warning when a
  mated part carries a non-identity own transform. Positioning behavior
  unchanged; warning-only by design.
- **ADR 0054 (D-034)** — `opus/adr-0054-world-joint-frames`. Mate records
  gain `joint_world` and `joint_world_zero`: a world point ON the joint
  axis plus the world axis direction, at the posed and zero
  configurations. Revolute frames coincide (rotation about own Z);
  prismatic origin slides by travel. Points full-transform, axes
  rotation-only.
- **ADR 0055 (D-031)** — `opus/adr-0055-density-unit-contract`. The
  `density=` contract is now explicit: g/mm³, documented in `publish()`
  and README. New `density_unit=` ("g/mm^3" default, "kg/mm^3" ×1000)
  normalizes at publish time and records `density_unit_declared`;
  unknown unit raises at the design line. Mass/inertia labels can no
  longer be silently wrong by 1000×.
- **ADR 0056 (D-033)** — `opus/adr-0056-robotics-inertia-guidance`.
  `inertia_link_frame_mass_semantics.recommended_use` points robotics
  consumers at the body-frame mass-scaled tensor; new
  `docs/inertia-consumers.md` gives the worked 30°-rotated example, the
  three-tensor trap, and the exact URDF `<inertial>` recipe with
  g·mm² → kg·m² conversion.
- **ADR 0057 (D-032)** — `opus/adr-0057-feature-tolerance-metadata`.
  `publish_feature(..., tolerance={fit, nominal, tol_plus, tol_minus,
  note})` with a closed key set validated loudly at publish time; the
  dict rides the existing feature passthrough into `spatial.json`, and
  `bom.json` gains a per-run `tolerances` rollup. ISO 286 resolution and
  STEP/DXF GD&T embedding are documented out of scope.

Process notes. Two agent tracks stopped mid-flight "waiting on a
monitor" after launching their full-suite runs; both were resumed with
instructions to run the gate in the foreground and finished cleanly —
same lesson as the pipe-masking issue last round: subagents must block
on their own gates. Track C's full-suite run caught a real pre-existing
trap: importing the `cadx.publish` module rebinds the package attribute
`publish` from the re-exported registry function to the module, so
`from cadx import publish` is import-order-dependent under the full
suite (fixed in-track by importing from `cadx.registry`; a repo-level
rename remains open). Merge protocol as before: sequential
rebase-onto-master A→B→C→D with a full-suite gate per merge
(265 → 276 → 290 → 301 green), fast-forward merges only, feature
branches preserved. Suite grew 259 → 301.


## 2026-10-23 — Fix: parametric sweeps lose sibling imports and error text

- Source: `../road-ugv/LOG.md` (ADR 0004 entry) reported that `parametric`
  sets of `cad/ugv.py` failed with `run_status: error` and no message. Cause:
  `cadx.worker` runs as `python -m`, so `sys.path` held the caller's working
  directory, not the design's. road-ugv worked around it by walking
  `Path(__file__).parents`; the sweep re-runs `source_snapshot.py` from the
  artifact directory, where that walk finds no `_shared.py`.
- Fix (bug fix, no ADR): `cadx.runner.run_design` takes `import_dir`
  (default: the source's directory) and passes `--import-dir` to the worker,
  which puts it first on `sys.path`. `cadx.evaluate._run_param_set` passes the
  original design directory from the run's `diagnostics.json` `source`.
  Failed sets now carry `errors: [{type, message}]`.
- Red: 2 new tests in `tests/test_parametric.py` failed with
  `ModuleNotFoundError: _helper`. Green after the fix. Verified on road-ugv's
  real design: `arm_sweep_clear` ran 5/5 sets and passed.
- Added the missing README "Status" and "Development" sections required by
  AGENTS.md. Baseline full suite: 301 passed in 13 m 24 s.
- Proposal (not implemented): `clearance` (via `_object_by_ref`) raises
  `KeyError` for an unknown label and aborts the whole `cadx evaluate`, seen
  when road-ugv ran with `show_envelopes: false`. ADR 0021 made
  `dimension`/`topology` degrade to a failed check; `clearance` should too.
- Proposal (not implemented): road-ugv's `sys.path` walk in `cad/ugv.py` is
  now redundant and can be removed there.

## 2026-10-23 — Fix: AABB clearance with an unknown label aborts evaluate

- Seen when road-ugv's `cad/ugv.py` ran with `show_envelopes: false`: four
  `clearance` checks name `tyre_env_*` labels that are then unpublished, and
  the `KeyError` from `_object_by_ref` aborted `cadx evaluate` with no
  `checks.json`. The `method: exact` path already failed gracefully.
- Fix (bug fix, no ADR; ADR 0021 contract): `_check_clearance` fails the one
  check with `error` naming each unknown label or non-`obj.` reference.
  Removed `_object_by_ref`, which had no other caller.
- Red: 2 new tests in `tests/test_graceful_evaluation.py` failed (evaluate
  exited non-zero). Green after the fix. Re-run on road-ugv: all 17 checks
  scored, the 4 tyre checks fail with `no object 'tyre_env_…'`.

## 2026-10-31 — Fix: `cadx render` crashes on multi-part hollow assemblies

Reported: `cadx render` dies on a multi-part hollow assembly with a
degenerate SVG arc on grazed sections and with a `ShapeList` → `Compound`
`TreeError` in `_plane_section`. Three defects, all in
`src/cadx/renderer.py`, all bug fixes (no ADR).

- **`ShapeList` section pieces.** On build123d 0.10
  `Solid.intersect(Plane)` returns a `ShapeList` — a plain `list` subclass,
  not a `Shape` — whenever the cut yields several disjoint non-compound
  pieces. A hollow part makes that ordinary: a tube cut by a plane through
  its own axis sections into one face per wall. `_plane_section` appended the
  list as a single child, so `Compound(children=...)` raised
  `anytree.TreeError` ("Cannot add non-node object"), and a lone hollow solid
  returned the bare list to callers that expect a shape. New
  `_section_pieces` flattens every `intersect` result, so `_plane_section`
  always returns one shape or `None`.
- **Grazed section on the camera axis.** `project_to_viewport` aims the camera
  at `shape.center()` and then calls `gp_Ax2::SetYDirection`, which throws
  `gp_Dir::Crossed() - result vector has zero norm` when the look direction
  is (anti)parallel to `viewport_up`. The existing `_nonempty` guard covered
  only empty shapes, but ordinary geometry reaches it: the `top` and
  `section_xy` cameras sit on +Z, so a part symmetric about +Z and grazed by
  its own section plane has a section centroid of exactly `(0, 0, 0)`. A
  hollow rectangular housing flush with `z = 0` is the minimal case. New
  `_viewport_up` keeps build123d's `(0, 0, 1)` default for every
  well-conditioned view and falls back to `(0, 1, 0)` — conventional top-view
  up — for a camera looking along ±Z. The 1e-6 collinearity tolerance also
  catches the near-collinear cases, which did not throw but oriented the
  image off a cross product of ~1e-16.
- **Degenerate SVG arc.** `ExportSVG` converts every arc into an
  `svgpathtools.Arc`, whose constructor asserts the two ends differ and no
  radius is zero, and fails with a bare message-less `AssertionError` that
  aborts the render. The reachable trigger is a precision mismatch:
  `ExportSVG` rounds path points to 1e-6 mm (`precision=6`) while OCCT calls a
  curve closed only within `Precision::Confusion` (1e-7 mm). An arc whose
  ends are 1e-7..1e-6 mm apart is therefore open to OCCT and a single point
  to the exporter — and a plane grazing a cylindrical or spherical wall
  produces exactly that, a near-complete boundary circle with a hair-thin
  gap, so a whole circle is at stake rather than a sliver. New
  `_svg_exportable_edges` replaces such an arc with the closed curve it rounds
  to and drops the arcs that genuinely cannot be drawn (zero radius, zero
  ellipse minor radius from a circle projected exactly edge-on, and arcs below
  the exporter's own 1e-6 length floor, which it skipped with a warning while
  leaving an empty path element behind). `_write_projection_svg` now passes
  `precision=SVG_PRECISION` to the exporter so the filter and the exporter
  cannot drift apart.

Red: 10 of 11 new tests in `tests/test_hollow_section_render.py` failed, the
end-to-end one with the reported `TreeError`. Green after the fixes. A
1500-case randomized sweep of grazed/hollow sections (hollow tubes, shells,
housings, cones, tori, cross-bored parts, rotated and offset so a section
plane lands on a feature boundary) reproduced the camera crash 7 times and
skipped 18 sub-1e-6 arcs with warnings before the fix.

Note on scope: the degenerate-arc mechanism is confirmed — a 3e-7 mm gap in a
62.8 mm circle aborts `ExportSVG` — but the sweep never produced one straight
out of the hidden-line projector, so the exact source geometry from the
report is unconfirmed. If a design still fails, the traceback will say which
arc the projector emitted.

Verified after the fix: the full suite is `316 passed in 611.30s`, which is the
305-test baseline plus the 11 new tests, with no regressions. The same 1500-case
sweep re-run against the fixed renderer reports 0 crashes in every category and
0 skipped-arc warnings, with a worst arc end-gap of 2.83e-6 mm — above the 1e-6
rounding grid, so no arc now lands in the window that aborts the exporter.

Process note: the two verification runs above both finished within 40 minutes,
but three background waiters polling `pgrep -f "pytest tests/"` matched their
own command lines and span for 12 hours without reporting, and the gate log was
written with a doubled `-q` that suppresses pytest's result line. Both are in
LESSONS.md.

## 2026-11-24 — Full code review; seven defect classes fixed

Requested: a comprehensive review and an appraisal of the codebase after a run
of bug-fix commits, with obvious bugs fixed. All 17 modules in `src/cadx/`
were read in full and each finding below was reproduced through the CLI before
it was fixed or recorded. Branch `claude/fix-review-2026-11-24`. Bug fixes, so
no ADR.

Fixed (red: 36 of 40 new tests failed; the other 4 pin behavior that must not
change):

- **Malformed checks aborted `cadx evaluate`.** Eight more instances of the
  ADR 0021/0022 crash family: `feature_count` without `equals`,
  `center_of_mass` without `expected`, `stability` without `support`,
  `clearance` with one reference, an `interference` reference without `obj.`,
  a DFM rule entry without `rule`, a check without `id`, and
  `feature_alignment` on a published hole with no `axis` (`KeyError: 'axis'`;
  the `cadx init` starter publishes its holes that way). Fix:
  `evaluate._evaluate_check` is now the one per-check boundary. Any exception
  inside a check becomes a failed record with `error`. An unknown `type` still
  raises (`UnsupportedCheckType`, a `ValueError`), as documented.
  `feature_alignment` names the feature that lacks a `center` or `axis`.
- **Checks passed without comparing anything.** A `dimension`/`topology`/
  `clearance` check with none of `equals`/`min`/`max` (for example the typo
  `equal: 80`) passed. A `manufacturability` rule with an unknown name was
  skipped, so the check passed. `min_tip_angle_deg` without `com_height` was
  skipped. All three now fail with an `error`. The unknown-rule skip was
  pinned by `test_unknown_rule_and_passing_slot` (written for branch coverage
  in ADR 0018, which does not state the skip as a decision); that test now
  asserts the failure. This is the one fix that reverses a tested behavior.
- **`interference` counted an unmeasured pair as clear.** A blanket
  `except Exception: volume = 0.0` turned any kernel failure into "no
  overlap". This is the mechanism behind D-001 (ADR 0030). An unreadable STEP
  or a failed `intersect` now fails the check and names the pair. On
  build123d 0.10 a non-overlapping `intersect` returns an empty `Compound`
  with volume 0 and does not raise, so valid runs are unchanged.
- **A check id was used as a path that gets deleted.** `_check_parametric`
  ran `shutil.rmtree(run_dir / "sweeps" / check["id"])`. The id `..` deleted
  the run directory; `../../x` or an absolute id deleted a directory outside
  it. `_sweep_dir_name` maps the id to one safe directory name.
- **Duplicate labels overwrote each other.** A second `publish("plate", ...)`
  replaced the first part's STEP/STL/GLB/DXF and shadowed it in every
  label-keyed check, with no warning. `publish` and `publish_sheet_metal` now
  raise `ValueError` on a repeated label.
- **Tilted parts lost their holes.** `inspector._detected_topology_features`
  decided "full cylinder" and "through" from world axis-aligned bounding
  boxes, which is only valid for a cylinder along X, Y, or Z. An 80 x 20 x 4
  plate with two 6 mm holes, placed with a 30 degree tilt, reported no holes
  and one phantom 60 mm slot. A cylinder off the principal axes is now
  measured in a frame aligned with its own axis. Records for principal-axis
  cylinders are unchanged.
- **`report.md` omitted the error.** A failed check with an `error` printed
  `observed: None / expected: None` and nothing else. The error line is added.

Gate: master baseline in a separate worktree `316 passed in 2862.86s`; the
branch `356 passed in 2466.52s` (316 + 40 new). Both timings are inflated by
another project's jobs holding the machine at load 10 on 8 cores; the
11-minute figure in the README is an estimate from the 2026-10-31 run plus
the 58 s the new tests take.

Documentation corrected: README claimed multi-part runs do not auto-flatten
(they do, one DXF per prism); the `cadx.dfm` module docstring and
`docs/coverage.md` still said the bend DFM rules are inert (ADR 0033 fixed
that) and that the folded solid is a rectilinear envelope (ADR 0034 replaced
it).

Appraisal:

- The core geometry is sound. Mate algebra, inertia aggregation, bend
  allowance, and the view-cone and stability maths were checked by reading and
  no error was found. The JSON contracts are consistent and the warning
  channels are well used.
- The dominant defect pattern is at input boundaries, and it has been fixed
  one instance at a time. Two of the three fixes before this review (AABB
  clearance on 2026-10-23, render on 2026-10-31) and ADRs 0021, 0022, and 0031
  are all the same class: one bad item aborts a whole command. Each fix covered the reported instance and left
  its siblings. The evaluator now has a single guard; the renderer and the
  loop do not (see proposals).
- The second pattern is fail-open defaults: an unknown or missing value is
  treated as "nothing to check" and the check passes. The harness is a gate
  for autonomous agents, so a silent pass is worse than a crash.
- Comments are much longer than AGENTS.md asks for. Many restate ADR content
  and history (for example `registry.publish_sheet_metal` has about 60 lines
  of comment for 40 of code). Two comments had become false.
- `runner.py` (1,530 lines) holds mate resolution, mass properties, exports,
  DXF flattening, and process control, and `worker.py` imports 12 private
  names from it. `_resolve_export_path` exists in five copies, `_object_index`
  in three, `_point_segment_distance` and `_vector_from` in two each.
- Tests are behavioral and broad (356 tests), but the suite takes 10 to 13
  minutes and has no fast subset, which AGENTS.md requires. There is no
  linter, type checker, coverage run, or CI configured.

Proposals (not implemented; each changes behavior or structure):

1. Validate `requirements.yaml` once, before evaluation, against a per-type
   table of required and allowed keys. This would reject unknown keys such as
   `equal:` for every check type and replace the scattered guards.
2. Parametric sets replace the run's parameters instead of overlaying them.
   A run with `tilt: 30` swept with `{unrelated: 1}` evaluates at the design's
   default `tilt` (reproduced: bbox z 4.0, not 13.46). A stack-up study
   probably expects the other parameters to stay at the run's values. ADR 0020
   does not say which is intended.
3. `cadx run --params typo.yaml` runs with empty parameters and reports
   `ok`. A path given explicitly should have to exist.
4. `cadx evaluate` exits 0 when checks fail; `sweep` and `loop` exit 1.
5. Renderer: guard each view and section separately, so one projection
   failure costs one view and a `render_view_failed` warning. All three
   2026-10-31 crashes would have been contained by this. `cadx loop` should
   treat a render failure as a warning, because evaluation does not need it.
6. `cadx loop` stops at the first failed run without calling the agent
   command, so the agent cannot repair a syntax error it introduced. The agent
   command also has no timeout.
7. Sheet metal: the folded solid's inside radius is
   `inside_radius + (k_factor - 0.5) * thickness`. Below zero (for example
   R 0.2, k 0.33, t 3) the solid is invalid (`is_valid` is False) and is still
   exported. `angle_deg <= 0` raises a raw OCCT error. The docstrings call the
   flange inputs "outside flange lengths", but they are straight-leg lengths:
   the folded bounding box is `flange + rho + t/2`.
8. A cylinder that does not span the part is reported as `cylindrical_boss`
   whether it is a boss, a blind hole, or a through hole in a flange. The DFM
   rules compensate by treating bosses as holes. A `convex`/`concave` flag
   from the face orientation would separate them.
9. When detection confirms an explicit feature, the explicit record is kept
   and the detected one is dropped, along with its `axis` and `through`. The
   merge could copy the detected facts the publication lacks, which would make
   `feature_alignment` work on publications without `axis`.
10. `interference` silently falls back to AABB overlap for every pair when any
    selected object has no STEP export. The record should state the method.
11. `feature_count` accepts only `equals`; `feature_dimension` accepts only
    `equals` and a `kind` selector. `dimension` accepts `min`/`max`.
12. `bend` checks are not scoped to a part; `count` spans all sheet parts.
13. `compare` reports only bbox size deltas for objects present in both runs.
    Added and removed objects and features are not reported.
14. Translucent rendering composites one full-size RGBA overlay per facet
    (cost: facets x pixels). Crop the overlay to the facet's bounding box.
15. `materials._PART_META_HINTS` matches substrings in order, so
    "glass-filled nylon" and "fiberglass" render as translucent glass.
16. Rename `cadx/publish.py` (LESSONS 2026-07-24): importing it rebinds the
    package attribute `cadx.publish` from the function to the module.
17. Split `runner.py` by concern and move the shared helpers listed above
    into one module.
18. Mark kernel tests and add a fast suite of the kernel-free tests; add
    `ruff` and a type checker to `pyproject.toml`.
19. Labels are used as file names without validation; a label containing `/`
    produces `export_failed` warnings and `..` writes outside the run
    directory.

## 2026-12-01 — Review proposals 1–15 and 19 implemented (ADRs 0058–0066)

The user asked for all 19 proposals from the 2026-11-24 review, built by Opus
5.5 sub-agents. Wave one ran five agents in separate worktrees, grouped so no
two edited the same module. Each wrote its ADR first, worked red-green, and
committed locally; the coordinator (Claude) read every source diff, merged,
and ran the suite. Wave two (proposals 16–18) is recorded in the next entry.

| Proposal | ADR / branch | Result |
|---|---|---|
| 2 | 0058 `opus/adr-0058-parametric-overlay` | A parametric set overlays the run's parameters (`params.resolved.yaml`). The record gains `base_params`. A run directory without recorded parameters runs the set alone and carries a `warning`. |
| 10, 11, 12 | 0059 `opus/adr-0059-check-expressiveness` | `interference` records `method` and, on fallback, `fallback_reason` and `objects_without_step`. `feature_count` and `feature_dimension` accept `equals`/`min`/`max` and one shared selector. `bend` accepts `object: obj.<label>`. |
| 1 | 0060 `opus/adr-0060-requirements-validation` | `evaluate._CHECK_SCHEMAS` is the per-type key table; `_validate_check` runs inside the per-check boundary. Unknown key, missing key, wrong kind, or an empty check fails that check and names the key. Five scattered guards were removed. |
| 3, 4, 19 | 0061 `opus/adr-0061-input-exit-contract` | An explicit `--params` must exist; a params file must be a YAML mapping. `cadx evaluate` exits 1 on a failed check. Labels must match `[A-Za-z0-9_][A-Za-z0-9_-]*`, at most 128 characters. |
| 6, loop half of 5 | 0062 `opus/adr-0062-loop-robustness` | `cadx loop` hands a failed run to the agent (`CADX_RUN_STATUS`, `CADX_DIAGNOSTICS_PATH`), records a render exception as a warning, and kills the agent's process group after `--agent-timeout-seconds` (default 1800, 0 disables). |
| renderer half of 5 | 0063 `opus/adr-0063-render-view-isolation` | Each view, section, raster, and shot is guarded; a failure yields a `render_view_failed` warning. `render` and `shots` return `error` (exit 1) only when every output failed. |
| 14, 15 | `opus/fix-render-overlay-and-material-hints` | Translucent facets composite over their pixel box only: 2.50 s to 0.32 s on a 2,304-facet scene, byte-identical output. Material hints match whole words; a filled polymer takes its base polymer's preset. |
| 7 | 0064 `opus/adr-0064-sheet-metal-bend-validity` | `bend_chain` rejects a bend whose inside-fibre arc is under 0.01 mm, an angle outside (0, 180], and non-numeric keys, naming the bend and the smallest working radius. An invalid folded solid raises. Docstrings say "straight-leg lengths". |
| 13 | 0065 `opus/adr-0065-compare-added-removed` | `cadx compare` adds objects added/removed, per-object metric deltas, feature and check changes, and `summary.identical`. Old keys are unchanged. |
| 8, 9 | 0066 `opus/adr-0066-feature-classification-merge` | Detected cylinders carry `convex`; concave is `cylindrical_hole` at any depth, and `through` means open at both ends (probed). A confirmed publication gains the detected facts it lacks, listed in `detected_fields`. The DFM hole rules no longer measure bosses. |

Coordinator changes after review, each red-green on its own branch:

- `claude/fix-filled-polycarbonate-hint`: the filled-polymer rule returned the
  base polymer's preset, which for polycarbonate is translucent `glass`. A
  filled polycarbonate now has no preset.
- `claude/adr-0061-label-hyphen-digit`: the agent's label rule was the
  strictest that nothing in use violated (`[A-Za-z][A-Za-z0-9_]*`), which is
  what the brief asked for and was the wrong brief. Hyphens and a leading
  digit or underscore are safe as file names and in `obj.<label>`, so the
  rule was widened before it shipped. `motor-mount` and `2020_rail` were run,
  exported, and evaluated through the CLI.
- `claude/adr-0060-close-vacuous-bend-dfm`: a `bend` check with no clause and
  a `manufacturability` check with no `rules` still passed. Both now fail,
  and so does an empty `rules`, `params`, or `view_cone.targets` list.
- `claude/fix-wave1-merge-test`: the only cross-branch failure. The ADR 0066
  starter test asserted exit 0 from a `cadx evaluate` whose one check fails
  by design, which ADR 0061 turned into exit 1.

Behavior changes a user of earlier versions will notice:

- `cadx evaluate` exits 1 when a check fails (48 existing tests asserted 0).
- A requirement key the evaluator does not know now fails its check.
- A blind hole is `cylindrical_hole` with `through: false` and `depth`, not
  `cylindrical_boss`. A shaft that spans the part is `cylindrical_boss`, not
  `cylindrical_hole`. Auto feature ids are numbered per kind, so some
  renumber. `cadx bom` hole counts include blind holes.
- A sweep set that omits a parameter now runs at the run's value, not the
  design's default.
- `cadx loop` no longer stops at the first failed run when an agent command
  is given.

Gate: `1 failed, 845 passed in 739.44s` on the merge (the failure is the
cross-branch test above; it passes after its fix, 846 in total). Master before
the wave: 356.

Dead end worth keeping: cropping the translucent overlay and drawing the
polygon shifted into it is not pixel-identical, because PIL's polygon fill is
not translation-invariant (6 of 2,304 facets differed by one pixel). The fix
draws at absolute coordinates into one reused scratch overlay and composites
only the facet's box.

Found by the agents, out of scope, not fixed (proposals):

1. `evaluate_run` does not check that `--requirements` exists (traceback
   path, exit 1), and an empty requirements file gives zero checks and
   `pass`. The top-level keys of a requirements file are not validated.
2. `docs/specs/agentic-cad-harness-spec.md` has an example
   `manufacturability` check with a top-level `rule:` and the unimplemented
   type `assembly_clearance`.
3. `cadx compare` pairs features by id. Detected ids are numbered in
   detection order, so adding a part can show renumbered features as removed
   plus added. Matching by geometry would fix it (deferred in ADR 0065).
4. When `_write_projection_svg` returns False for an empty shape, a stale SVG
   from an earlier render stays in `views/`.
5. `_render_shaded` with a canvas under 96 px in either dimension computes a
   negative fit scale and mirrors the image.
6. Conical faces (a countersink cone) are not detected as features.
7. The ADR 0058 overlay is shallow: a set that names a mapping-valued
   parameter replaces the whole mapping.
8. A `--params` file deleted by the agent in mid-loop raises out of
   `cadx loop` as a CLI error instead of going to the agent as a failed run.
9. Sheet metal: drawing the folded solid at the true inside radius would
   remove the ADR 0064 limit, and would move every bent design by
   `(0.5 - k) * t` per corner (deferred in ADR 0064).

## 2026-12-01 — Review proposals 16–18 implemented (ADRs 0067–0068)

Wave two ran two Opus 5.5 agents after wave one merged, because both touch
files every other change touches. The tooling agent did not edit `src/` while
the layout agent restructured it, and finished `src/` in a second phase on
the merged tree. All 19 proposals of the 2026-11-24 review are now done.

| Proposal | ADR / branch | Result |
|---|---|---|
| 16, 17 | 0067 `opus/adr-0067-module-layout` | `cadx/publish.py` is `cadx/apexmesh.py`, so importing it no longer rebinds `cadx.publish` (breaking for anyone importing the module by its old name; no shim is possible). `runner.py` went from 1,537 to 225 lines and keeps process control; the rest is `placement.py`, `mass.py`, `normalize.py`, `exports.py`. `shared.py` holds the one definition of `resolve_export_path`, `object_index`, `point_segment_distance`, `vector_from`. No module imports an underscore-prefixed name from another. |
| 18 | 0068 `opus/adr-0068-fast-suite-and-lint`, `opus/adr-0068-src-lint` | A `kernel` marker (346 tests) and a fast suite of 512 tests in 38 s. `--block-kernel` makes build123d and OCP unimportable in the session and its subprocesses, which proves the marking. `ruff` (F, B, E4, E7, E9, W6) and `mypy` are configured and clean on `src` and `tests`. |

Coordinator checks and changes:

- The "pure move" claim of ADR 0067 was checked independently: the syntax
  tree of all 283 function and class definitions before the split was
  compared with the tree after it, with leading underscores stripped. Every
  difference was a rename, a docstring, or one of two rewrites in `shared.py`
  that were read and found equivalent.
- `claude/adr-0068-restore-package-find`: the ADR 0068 edit of
  `pyproject.toml` deleted `[tool.setuptools.packages.find]`. Restored.
- In the lint pass, 28 `zip` calls keep the old truncating behavior with an
  explicit `strict=False` and 6 use `strict=True` where both sides have equal
  length by construction. The pass added no `type: ignore`, one `cast`, and
  found no real defect.

Gate on the final merge: `858 passed in 693.52s`; fast suite
`512 passed, 19 skipped, 258 deselected in 37.86s`; `ruff check src tests`
and `python3 -m mypy` clean.

Observation: the fast suite is fast only with `--block-kernel`. Unblocked,
the same 512 tests take about 6 minutes, because every `cadx` subprocess
imports build123d (about 2 s) through the guarded probes in the run path even
for a synthetic design. The blocked run takes the fallback branch of those
probes; the kernel branch is covered by the extended suite.

Proposals (not implemented):

1. Skip the build123d import in a run that publishes no real shape, so the
   unblocked fast suite is fast too.
2. Validate vector lengths at input boundaries. These sites truncate a
   vector of the wrong length silently: `evaluate._axis_alignment` (a
   2-component axis or center gives a wrong angle or offset),
   `compare._vector_delta`, the feature-center distance in `dfm._pair_gap`,
   `placement.placement_position` and its callers, and
   `normalize._translate_bbox`.
3. `spatial.json` with `"objects": null` raises a `TypeError` inside
   `_check_interference` (caught by the per-check boundary) instead of a
   named error.
4. `cadx run missing.py` prints a Python traceback on stderr before its JSON
   error (`FileNotFoundError` from `shutil.copy2` in `run_design`).
5. `evaluate.py` is now the largest module (about 1,870 lines) after ADRs
   0058 to 0060. Splitting the key table and validator from the check
   implementations would follow the ADR 0067 pattern.
6. `tests/test_sheet_metal_bend_validity.py` marks its whole grid `kernel`,
   although 40 of the 148 cases are kernel-free.
7. `docs/specs/*.md` cite `runner.py` line locations that ADR 0067 moved.


## 2026-12-01 — The 16 follow-up proposals implemented (ADRs 0069–0077)

The user asked for the 16 proposals left by the two entries above: nine
under "Found by the agents" (called A1 to A9 here) and seven under
"Proposals (not implemented)" (B1 to B7). Wave one ran five Opus 5.5
sub-agents in separate worktrees, grouped by module. Wave two ran two more
after wave one merged, because splitting `evaluate.py` and changing the run
path touch files every other change touches. The coordinator (Claude) read
every source diff, merged, and did the two documentation items itself.

| Proposal | ADR / branch | Result |
|---|---|---|
| A1 | 0069 `opus/adr-0069-requirements-file-contract` | `files.load_requirements` and `evaluate.load_checks`: a requirements file that is missing, unparsable, empty, not a mapping, defines no checks, has an unknown top-level key, or states a unit other than `mm` is a named error (exit 1, no traceback, nothing written). `cadx sweep` on a file with no `parametric` check is an error too; it used to pass. |
| A2, B7 | `claude/fix-spec-doc-references` | The harness spec's example checks pass the ADR 0060 validation; the deficiency specs name symbols by their current module. |
| A3 | 0071 `opus/adr-0071-compare-feature-pairing`, `opus/adr-0071-id-fallback` | `cadx compare` pairs detection-numbered features by geometry first, then by id. `changes.features.renumbered` maps left ids to right ids. |
| A4, A5 | `opus/fix-render-stale-svg-and-small-canvas` | A view or section that produces nothing removes its earlier SVG. The fit margin is `min(48, min(size) // 4)`, so a canvas under 96 px is no longer mirrored; output is byte-identical from 192 px up. |
| A6 | 0073 `opus/adr-0073-conical-feature-detection` | Full conical faces are detected as `conical_hole` or `conical_boss` with `diameter_major`, `diameter_minor`, `included_angle_deg`, and `depth` or `height`. A countersink records its bore in `countersink_of`. Existing ids do not renumber. |
| A7 | 0070 `opus/adr-0070-parametric-deep-overlay` | A sweep set merges into mapping-valued run parameters key by key, to any depth. A set cannot remove a key. |
| A8 | 0074 `opus/adr-0074-loop-params-failure` | From iteration 2 on, a params, design, or requirements file that breaks is a failed iteration handed to the agent, with the message in a diagnostics-shaped file beside `loop.json`. |
| A9 | 0075 `opus/adr-0075-sheet-metal-true-inside-radius` | The folded solid has the stated inside radius. The flat pattern, developed length, and `bends.json` are bit-for-bit unchanged. The ADR 0064 k-factor limit is gone; all 40 cases it rejected now build. |
| B1 | 0077 `opus/adr-0077-lazy-kernel-import` | A run that publishes only plain dict geometry no longer imports build123d: 2.5 s to 0.23 s per run, and the unblocked fast suite from 8 min 24 s to 66 s. |
| B2 | 0072 `opus/adr-0072-vector-length-validation`, `claude/adr-0072-remaining-zip-sites` | `shared.require_vector3` rejects a vector that is not three finite numbers, by field name, at every input boundary. One truncating `zip` remains (`inspector._with_bbox_size`, which reads a `diagnostics.json` of any age). |
| B3 | `opus/fix-interference-null-objects` | `"objects": null` or `"features": null` in `spatial.json` is a named check error at all 15 sites in the evaluator. |
| B4 | `opus/fix-run-missing-design` | `cadx run missing.py` and `cadx loop missing.py` give `design file not found: PATH`, exit 1, no traceback, no run directory. |
| B5 | 0076 `opus/adr-0076-evaluate-module-layout` | `evaluate.py` went from 1,972 to 345 lines; the checks are in `requirements.py`, `check_refs.py`, `object_checks.py`, `feature_checks.py`, `mass_checks.py`, `view_cone.py`, and `parametric.py`, each under 500 lines. |
| B6 | `opus/fix-bend-validity-kernel-marks` | The bend-validity grid marks `kernel` per case: 42 cases run in the fast suite. |

Coordinator changes after review, each red-green on its own branch:

- `opus/adr-0071-id-fallback` (sent back to the agent): the brief said a
  feature that moved beyond the pairing tolerance is removed plus added. That
  made every detected feature of a moved or resized part show as removed plus
  added, where id pairing had shown one `changed` record. Features that
  geometry does not pair now fall back to their id.
- `claude/adr-0069-loop-requirements-preflight`: ADRs 0069 and 0074 met at
  `cadx loop`. A bad requirements file was found only after run `0001` and its
  render, and came out as a traceback. The loop now checks the design and the
  requirements file before the first run, and `cli.main` reports
  `RequirementsFileError` as JSON. Two ADR 0074 test assertions follow the
  named error class.
- `claude/fix-zero-radius-bend-phantom-slot`: ADR 0075 made
  `inside_radius: 0` buildable. Such a bend has an outside arc and no inside
  arc, so the bend-arc suppression (D-023), which looks for the concentric
  pair, missed it: a U channel with sharp bends reported one phantom slot, a
  hat channel two. On a part that publishes a zero-radius bend, a convex
  partial cylinder is now a bend arc.
- `claude/adr-0072-remaining-zip-sites`: applied the ADR 0072 classification
  of the 14 truncating zips outside the agent's files.

The "pure move" claim of ADR 0076 was checked independently, as for ADR 0067:
the syntax tree of all 75 top-level definitions of `evaluate.py` before the
split was compared with the trees after it, with leading underscores and
docstrings stripped. All 75 are identical; the only new definition is
`evaluate.__all__`.

Behavior changes a user of earlier versions will notice:

- The folded dimensions of every bent sheet-metal part change. At each bend
  of angle θ the following legs move by `(0.5 - k)·t·(sin θ, 1 - cos θ)`. A
  40 x 25 mm L in 3 mm sheet at k 0.44 goes from 45.82 x 30 x 30.82 mm to
  46 x 30 x 31 mm. Folded volume, and so mass, rises by 0.39 % on that part.
  A zero-length leg and an inside radius of 0 now build.
- A requirements file with no checks, an unknown top-level key, or
  `units` other than `mm` is an error for `evaluate`, `sweep`, and `loop`.
  `cadx sweep` without a `parametric` check is an error.
- `spatial.json` gains `conical_hole` and `conical_boss` features on parts
  with countersinks, chamfered bores, or chamfered round bosses.
- `cadx compare` output gains `changes.features.renumbered`, and `changed` is
  keyed by the left run's id.
- A placement, mate frame, feature center, or axis that is not three finite
  numbers fails the run or the check. A string coordinate such as `"1.5"` is
  rejected.
- A sweep set that names part of a mapping-valued parameter keeps the rest of
  the mapping.

Gate on the final merge: `1177 passed in 439.39s`; fast suite
`719 passed, 22 skipped, 346 deselected in 51.88s` blocked and
`719 passed, 458 deselected in 55.89s` unblocked; `ruff check src tests` and
`python3 -m mypy` (29 source files) clean. The wave-one merge alone was
`1163 passed in 929.52s`.

Found during this work, out of scope, not fixed (proposals):

1. `cadx shots <missing directory>` exits 0 with `status: ok` and no shots.
   `inspect`, `render`, `bom`, and `evaluate` on a missing run directory print
   a traceback before their JSON error.
2. A `stability` check with `support: []` writes `"margin": -Infinity` to
   `checks.json`, which strict JSON parsers reject.
3. A `parametric` check with no sub-checks passes every set whose run
   succeeds.
4. An unknown check `type` raises `UnsupportedCheckType` out of
   `evaluate_run`, so the CLI prints a traceback.
5. A requirements-file error leaves an earlier `checks.json` in the run
   directory, which a reader can take as current.
6. The null-list pattern of B3 remains outside the evaluator:
   `dfm.evaluate_manufacturability`, `bom.py`, `compare.py`, `renderer.py`,
   and `shared.object_index`.
7. `placement_position` returns `None` for a placement it does not recognise
   (an int, a mapping without `position`), so the part is silently unplaced.
   `placed_object` swallows a failed `located()` the same way while the
   placement record still shows the position.
8. `mass_checks` does not validate the length of an assembly
   `center_of_mass` or of a `region` min/max; `evaluate`'s `_vector3` helper
   accepts booleans and strings.
9. `object_checks.check_bend` reads a missing bend `angle` as 0, so
   `angle: 0` matches bend rows that have no angle.
10. The DFM rules `hole_to_edge` and `min_web` measure a countersunk hole by
    its bore diameter, not the countersink's larger surface diameter.
11. The sheet-metal k-factor has no upper bound; `k > 1` is accepted.
12. A cylindrical face for which build123d returns no `radius` or
    `axis_of_rotation` (seen on a slot cut with a box-plus-cylinders cutter)
    raises `AttributeError` in `inspector._detected_topology_features`.
13. Detection of a plate with 100 countersunk or counterbored holes takes
    0.4 s against 0.045 s for plain holes, because the bore end probes reach
    the solid classifier (present before ADR 0073).
14. `cadx compare` can still mispair detected features when one edit both
    renumbers and moves them (pinned as it behaves in ADR 0071).


## 2026-12-01 — The 14 follow-up proposals implemented (ADRs 0078–0082)

The user asked for the 14 proposals at the end of the entry above (called C1
to C14 here). Six Opus 5.5 sub-agents worked in separate worktrees, grouped
by module so that no two edited the same source file. The coordinator
(Claude) read every source diff, merged, probed the seams, and made three
changes of its own.

| Proposal | ADR / branch | Result |
|---|---|---|
| C1 | `opus/fix-missing-run-directory` | `files.RunDirectoryError` and `files.check_run_dir`, called from `cli._dispatch`. A run directory that does not exist stops `inspect`, `render`, `shots`, `evaluate`, `sweep`, `compare`, `bom`, and `publish` with `run directory not found: PATH`, exit 1, no traceback, nothing written. A directory without the file a command reads gives `run directory PATH has no NAME`. `shots` used to exit 0. |
| C2 | `opus/fix-check-evaluator-inputs` | `stability` with `support: []` is a failed check with an error; it used to write `"margin": -Infinity`. Support points must be two finite numbers. A non-finite `min_margin`, `com_height`, `min_tip_angle_deg`, or `center_of_mass` `tolerance` is a named error. |
| C3, C4, C5 | 0078 `opus/adr-0078-evaluation-entry-contract` | An unknown check `type` fails alone with a "did you mean" and the list of known types; the other checks still evaluate. `UnsupportedCheckType` is removed. A `parametric` check needs a non-empty `checks` list, and an `interference` `between` needs two objects. `evaluate_run` deletes an earlier `checks.json` and `report.md` before it reads anything. |
| C6 | `opus/fix-null-spatial-lists-readers`, `opus/fix-compare-null-lists`, `claude/fix-cli-spatial-facts-error` | `SpatialFactsError` and `spatial_list` moved to `shared.py`; `shared.object_index`, the DFM rules, `bom`, `render`, and `shots` use them. `compare` raises a `ValueError` that names the file and key (exit 2, as its other input errors). |
| C7 | 0081 `opus/adr-0081-unrecognised-placement` | A placement that is given and cannot be interpreted fails the run and names the part: an unknown type, a mapping with an unknown key (with a suggestion) or no `position`, a list or mapping on a real shape, an object without `located()`, or a `located()` that raises. An empty shape is still returned unplaced. |
| C8 | `opus/fix-check-evaluator-inputs` | The ADR 0072 vector rule now holds for the assembly center of mass, an object-path center of mass, `region.min`/`max`, `expected`, and the bounding-box corners read by `clearance` and the `interference` fallback. `feature_checks._vector3` is removed; `check_feature_alignment` validates every vector that is present. |
| C9 | `opus/fix-check-evaluator-inputs` | A bend row without `angle` or `inside_radius` no longer matches a clause on it. A row that states 0 still matches 0. A boolean, string, or non-finite value in a row or clause is a named error. |
| C10 | 0079 `opus/adr-0079-dfm-countersink-surface-diameter` | `hole_to_edge` and `min_web` measure a countersunk hole at its widest countersink's `diameter_major`. The violation gains `countersinks: [{feature, countersink, diameter}]`. `min_hole_diameter` and `hole_to_bend` keep the bore. |
| C11 | 0082 `opus/adr-0082-k-factor-bounds` | `0 <= k_factor <= 1`, from the definition of the k-factor. Above 1 the error gives the percentage and millimetre conversions. Above 0.5 the run carries a `k_factor_unusual` warning that names the DIN 6935 factor. The ADR 0075 neutral-radius rule is implied and removed. |
| C12 | `opus/fix-cylinder-face-without-radius` | A boolean can leave a cylinder as a trimmed surface, for which build123d returns no `radius` or `axis_of_rotation`. `inspector._cylinder_of` reads the cylinder from the OCCT adaptor at all three read sites. A slot cut with a box and two cylinders gives the same record as a `SlotOverall` cut. |
| C13 | `opus/fix-bore-end-probe-cost` | `inspector._end_topology` answers "is this bore end open" from the face across the end circle and leaves the solid classifier for the cases the faces do not decide. A 10 x 10 plate: counterbored 0.733 s to 0.125 s, countersunk 0.434 s to 0.099 s, plain unchanged. 3,953 detection records over 113 calls are bit-identical before and after, and both methods agree on all 2,789 bore ends. |
| C14 | 0080 `opus/adr-0080-compare-renumber-and-move`, `claude/adr-0080-assignment-size-limit` | Pass two of feature pairing makes as many pairs per (`kind`, `source_object`) group as id pairing would, and chooses them by least total squared center displacement (an exact assignment, pure Python). A hole added first with the others moved now reports the added hole as added. |

Coordinator changes after review, each red-green on its own branch:

- `claude/fix-cli-spatial-facts-error`: the seam between C6 and C1. The
  readers raised `SpatialFactsError` and `cli.main` named only the file-input
  errors, so `bom`, `render`, and `shots` printed a traceback before their
  JSON error. The class is now a named input error (8 tests, all red first).
- `claude/adr-0080-assignment-size-limit`: the assignment is cubic. Measured
  on the merge: 1.5 s at 400 features, 24.6 s at 1,024, 196 s at 2,025, where
  the id pass it replaced was linear. A group whose problem would exceed
  `compare.ASSIGNMENT_SIZE_LIMIT = 500` rows pairs by id, the ADR 0071 rule.
  Recorded as an addendum to ADR 0080.
- `claude/fix-shared-finite-number`: two agents could not edit `shared.py`,
  so the same finite-number check existed in `mass_checks` and
  `object_checks`. Both now call `shared.require_finite`.

End-to-end probe on real runs (a countersunk plate where a parameter adds a
hole and moves the others by 5 mm, and a bracket at k-factor 0.8):
`compare` lists the added bore and its countersink as added and the three
moved pairs as `changed` and `renumbered`; `hole_to_edge` reports 1.0 mm at
the countersink where the bore alone reads 3 mm; `diagnostics.json` carries
`k_factor_unusual`.

Behavior changes a user of earlier versions will notice:

- A `parametric` check with no sub-checks is invalid, also when
  `fail_on_range_violation` is true. A sweep that only asserts "every set
  builds and stays in range" must state one sub-check.
- A check of unknown `type` is a failed check, not an aborted evaluation.
  `cadx.evaluate.UnsupportedCheckType` no longer exists. `cadx sweep` fails an
  entry of unknown type instead of skipping it.
- `cadx evaluate` removes `checks.json` and `report.md` when it starts.
- A missing run directory is exit 1 for every command. It is checked before
  option values, so it wins over a bad `shots --views` (which alone is still
  exit 2).
- A design that passed `placement={"pos": [...]}`, `placement=5`, or a list
  placement on a build123d shape used to run with the part at the origin. It
  now fails the run.
- A negative `k_factor` is rejected even when the neutral radius is
  positive, and `k_factor > 1` is rejected.
- `hole_to_edge` and `min_web` can report new violations on countersunk
  parts.
- `cadx compare` can report different `changed` and `renumbered` records
  when features both moved and renumbered.

Gate on the final merge: `1537 passed in 513.78s` (extended suite, on
merge `ff25034`, the last commit that changes source); fast suite
`1046 passed, 24 skipped, 358 deselected in 63.85s` blocked and
`1046 passed, 491 deselected in 67.18s` unblocked; `ruff check src tests` and
`python3 -m mypy` (29 source files) clean. The merge of the first four
agents alone was `1447 passed in 568.71s`.

Found during this work, out of scope, not fixed (proposals):

1. A blind hole with a ball end, or a point sharper than 90 degrees
   included, is detected with `through: true`: the end probes sit 1e-3 mm
   inside the wall, and the bottom surface has not left the wall by that
   much. Present before this work (checked on the pre-C13 code).
2. `min_web` pairs a counterbore's narrow bore with its own wide bore
   (coaxial, same object) and reports a web of 0.
3. `hole_to_bend` measures a countersunk hole by its bore, as `hole_to_edge`
   did before ADR 0079.
4. Requirement validation (ADR 0060) accepts YAML `.inf` and `.nan` as
   numbers, and `files.write_json` writes them. `mass_checks` now rejects
   them; `check_scalar_target`, `check_clearance`, `check_interference`, and
   the three feature checks can still put a non-finite number in
   `checks.json`. Rejecting them in the validator, and writing with
   `allow_nan=False`, would close every case.
5. An entry of `spatial.json` `objects` or `features` that is not a mapping,
   or an object without `label`, still raises `AttributeError` or `KeyError`
   in `bom`, the renderer, the DFM rules, and `shared.object_index`.
6. An `interference` check without `between`, on a run with fewer than two
   objects, passes while measuring nothing.
7. A `spatial.json` that is not valid JSON gives a traceback in
   `cadx evaluate`.
8. `evaluate._check_parametric` writes `sweeps/<id>/params.yaml` before
   `run_design` finds `source_snapshot.py` missing.
9. A dict publication's placement `orientation` is recorded in
   `spatial.json`, but its bounding box is only translated.
10. `placement._location_from`'s "cannot interpret" error and the synthetic
    mate "need 3-sequence frames" error can no longer be reached.
11. `placement.placed_object` relies on build123d 0.10's `is_null` being a
    property.
12. `compare` pass one (ADR 0071) is O(n·m) in pure Python: 3.5 to 5 s for
    500 features, and it is now most of the command's time. An index by
    rounded center would remove that and, with a faster solver, the
    `ASSIGNMENT_SIZE_LIMIT`.
13. `compare._tolerance_ratio` treats a NaN locating fact as agreeing with
    anything.
14. `compare._check_statuses` raises `TypeError` on `"checks": null` in
    `checks.json`.
15. `inspector._slot_features` does not detect a slot whose length runs off
    the X, Y, and Z axes (a `SlotOverall` plate turned 35 degrees about Z).
16. `inspector._countersink_target` loops over every countersink and bore
    pair: 0.06 s of the remaining 0.1 s on a plate of 100 countersunk holes.


## 2026-12-02 — The 16 follow-up findings implemented (ADRs 0083–0085)

The user asked for the 16 findings at the end of the entry above (called D1
to D16 here). Six Opus 5.5 sub-agents worked in separate worktrees, grouped
by module. The coordinator (Claude) read every source diff, merged, probed
the seams, and made five changes of its own.

| Finding | ADR / branch | Result |
|---|---|---|
| D1 | `opus/fix-blind-hole-shaped-bottom` | A blind hole with a ball end, a point sharper than 90 degrees, or a filleted floor is detected with `through: false`. `inspector._end_closure` closes an end when the face across the end circle is a cone, sphere, or torus about the hole's axis that lies beyond the end and within the bore radius. It runs only on ends the probes call open. `depth` is the cylinder length. |
| D2 | `opus/fix-min-web-coaxial-holes` | `min_web` no longer pairs two steps of one hole (same object, diameters more than 0.05 mm apart, axis lines within 0.05 mm), so a counterbored hole is not a web of 0. Overlapping holes on separate axes still violate. |
| D3 | 0083 `opus/adr-0083-hole-to-bend-surface-diameter` | `hole_to_bend` measures a countersunk hole at its countersink rim, like `hole_to_edge` and `min_web`. ADR 0079 decision 7 is superseded. |
| D4 | 0084 `opus/adr-0084-finite-numbers-in-artifacts`, `claude/adr-0084-check-record-overflow` | Every JSON artifact and stdout payload is strict JSON. The validator rejects `.inf` and `.nan` at every number of a check; `load_params` rejects them; `files.write_json` and `cli._print` refuse them, naming the value's JSON path; `files.read_json` rejects them with the command that rewrites the file. |
| D5 | `opus/fix-spatial-list-entries`, `claude/fix-spatial-list-no-cache` | `shared.spatial_list` checks each entry: a non-mapping entry, or an object without a string `label`, is a `SpatialFactsError` naming the list and index, at every reader. |
| D6 | `opus/fix-interference-vacuous-pass` | An `interference` check without `between` on a run with fewer than two objects fails with "no pair to measure". |
| D7 | `opus/fix-corrupt-artifact-json` | `files.ArtifactFileError`: a JSON artifact that is not UTF-8, empty, unparsable, or not an object is a named error, exit 1, no traceback (`compare` keeps exit 2). |
| D8 | `opus/fix-parametric-snapshot-preflight` | A `parametric` check on a run without `source_snapshot.py` fails before it creates or deletes anything under the run directory. |
| D9 | 0085 `opus/adr-0085-dict-geometry-orientation` | A rotation on dict geometry is a named error; it used to be recorded and not applied. A synthetic mate whose frames or parent carry a rotation is a `mate_failed` warning. Rotation was not applied instead, because a dict's center of mass is not moved even by a translation today, so it could not be rotated without changing unrotated runs. |
| D10 | `opus/fix-placement-dead-errors-and-is-null` | The two "unreachable" mate-frame errors were reachable through a hand-built `publish(mate={...})` spec with a `None` frame. They are now one check in `_mate_frames`. |
| D11 | same | `placed_object` calls `is_null` when it is a method. |
| D12 | `opus/fix-compare-pairing-cost` | Pass one looks candidates up in a hash grid: 0.17 s at 2,000 features, from 60 to 85 s. Pass two is a sparse exact assignment with k-d tree pricing; `ASSIGNMENT_SIZE_LIMIT` rises from 500 to 2,500. A 400-case corpus is byte-identical. |
| D13 | `opus/fix-compare-nan-and-null-checks`, `claude/fix-compare-nonfinite-after-adr-0084` | A NaN in either run's files stops `compare` at the read (ADR 0084), so it can no longer pair with anything. |
| D14 | `opus/fix-compare-nan-and-null-checks` | A malformed `checks.json` (`"checks": null`, a duplicate id) is a `ValueError` naming the file and key, exit 2. |
| D15 | `opus/fix-slot-off-axis` | An obround slot is detected in any pose, with `axis` the unit elongation direction. Both pairing passes require concave ends that bulge apart, which removes three phantom slots (ends of two different slots, a hole split by a slit, two rounded plate corners). |
| D16 | `opus/fix-countersink-target-cost` | Countersinks find their bore through a grid index: a 20 x 20 countersunk plate goes from 0.635 s to 0.32 s, and growth from 100 to 400 holes from 6.3x to 4.0x. |

Coordinator changes after review, each red-green on its own branch:

- `claude/fix-dfm-off-axis-slot-extent`: the seam between D15 and the DFM
  rules. `dfm._half_extent_along` took `length / 2` along the dominant axis
  of a slot and `width / 2` along the others, so a slot at 45 degrees whose
  end is 1.5 mm from an edge read as 10 mm clear and passed `hole_to_edge`.
  The reach along a coordinate axis is `(length - width) / 2 * |u| +
  width / 2`. Slots along X, Y, or Z keep their exact values.
- `claude/fix-compare-nonfinite-after-adr-0084`: the seam between D13 and
  D4. One agent taught `compare` to handle NaN (string spelling, a
  never-equal rule, pairing guards); the other made `read_json` reject NaN in
  every artifact. On the merge 28 compare tests failed and the handling was
  unreachable. It is removed, and the tests assert the read error. An
  integer check id, which the first agent had made an error although
  `cadx evaluate` writes one for YAML `id: 7`, is read as its decimal
  string.
- `claude/adr-0084-check-record-overflow`: the gap ADR 0084's agent reported
  and could not close in its files. Finite inputs can overflow inside a
  check; the strict writer then refused the whole `checks.json`.
  `evaluate._evaluate_check` now fails that check alone.
- `claude/fix-spatial-list-no-cache`: the entry check of D5 came with a
  module-level cache of validated lists, keyed by identity and length, to
  meet the 5 % cost bound of the brief. It missed an entry replaced in place
  and kept loaded lists alive. Removed: an evaluation of 2,000 features and
  50 checks takes about 35 ms without it.

The new assignment solver was checked independently of its author: 5,560
random groups (grids with ties, scatter, jitter, additions, removals,
resizes, missing centers; 1 to 400 records) were paired by the code before
and after, with no difference. Whole `compare_runs` on the merge: 0.33 s at
484 features and 2.9 s at 2,025 for a widened plate, where pass two alone
took 196 s; 8,100 features pair by id in 1.1 s.

Behavior changes a user of earlier versions will notice:

- A blind hole with a shaped bottom is `through: false`. So is a bore that
  ends in a taper narrowing to a smaller exit, as a counterbore's wide bore
  already was; the taper's `conical_hole` shows the smaller opening.
- Slots that run diagonally appear in `spatial.json`, and `hole_to_edge`
  judges them. A part whose rounded corners or split holes were reported as
  slots loses those records.
- A design that publishes a non-finite number (a NaN feature diameter, an
  infinite density) fails its run. A params or requirements file with
  `.inf` or `.nan` is rejected. An artifact written by an older cadx that
  holds `NaN` is rejected when read; `cadx inspect` rewrites `spatial.json`.
- `cadx shots` on a corrupt `diagnostics.json` exits 1; it used to exit 2.
- Dict geometry placed with a rotation fails the run.
- An `interference` check on a one-object run fails.
- `cadx compare` rejects a `checks.json` with a duplicate check id.
- `hole_to_bend` can report new violations on countersunk sheet parts, and
  `min_web` no longer fails every counterbored hole.

Gate on the final merge: `2337 passed in 497.04s` (extended suite, on
merge `796163d`, the last commit that changes source); fast suite
`1767 passed, 26 skipped, 372 deselected in 64.84s` blocked and
`1767 passed, 570 deselected in 68.72s` unblocked; `ruff check src tests` and
`python3 -m mypy` (29 source files) clean. The merge of the first five
agents alone was `1993 passed in 512.15s`.

Found during this work, out of scope, not fixed (proposals). Each round has
produced about as many findings as it closed (19, 16, 14, 16, now 23), and
they are increasingly edge cases; the first four below are the ones that can
give a wrong answer on an ordinary part.

1. `min_web` pairs equal coaxial bores in two walls (a clevis, a U channel
   with matching holes) although no web lies between them, and it measures
   the 3D distance between centers, so a counterbore's wide bore reports a
   web that is too large.
2. A dict publication's `center_of_mass` is not moved by a translation, so
   the assembly center of mass can sit outside the placed bounding box. This
   is the precondition for rotating dict geometry (ADR 0085).
3. A mapping mate frame with an `orientation` on a real shape is applied as
   a translation only, while `spatial.json` records the orientation.
4. `cadx evaluate` accepts duplicate check ids; `cadx compare` then rejects
   the `checks.json`. Requirement validation should require a unique id.
5. `parametric.joint_limit_violations` catches every exception and returns
   no violations, so a set `diagnostics.json` that is corrupt (not merely
   absent, which is the documented case) reads as "in range".
6. `hole_to_edge` measures against the object's world bounding box, which
   means nothing for a part rotated in the assembly (holes and slots alike),
   and `min_web` uses `width / 2` for a slot in every direction.
7. `hole_to_bend` ignores `frame` (known since ADR 0033).
8. A counterbore whose two steps both violate `hole_to_edge` gives two
   violations; there is no grouping by hole.
9. An `interference` `between` that names one object twice measures it
   against itself.
10. The DFM rules index `feature["id"]` when they record a violation, so a
    feature without an id gives a bare `KeyError` message.
11. An object whose `bbox` is missing or not a mapping raises `TypeError` in
    the renderer.
12. A `parametric` set whose `params` entry is not a mapping fails only
    after the sweep directory has been cleared.
13. `publish(mate=...)` accepts any mapping; a spec without `anchor` gives
    `mate_failed` with the message `'anchor'`.
14. The `or [0.0, 0.0, 0.0]` fallbacks in `placement._mate_frame_export` can
    no longer take effect.
15. `publish`, `publish_feature`, and `publish_part_meta` do not check
    finiteness at the design line; the run fails at the write, with a JSON
    path instead of the line.
16. A closing face that is a B-spline or a general surface of revolution is
    not recognised by `inspector._end_closure`, and a face across the end
    circle that is split into faces of different types falls back to the
    probes.
17. Duplicate object or feature ids in `spatial.json` resolve silently in
    `compare` (the last one wins).
18. An integer above about 1.8e308 in a locating fact raises `OverflowError`
    in `compare`, and a scalar metric delta can overflow to infinity.
19. `compare` pass two still grows faster than linearly on a widened plate
    (24 s at 8,000 features with the limit lifted), hence the limit of 2,500.
20. `compare.py` is 1,300 lines, about 600 of them the two assignment
    solvers and the k-d tree; they could move to a module of their own as a
    pure move.
21. `read_json` and `write_json` each walk the document once more: 38 ms
    against 11 ms to read a 1.4 MB `spatial.json`.
22. For groups under about 60 features the sparse solver is about 2.5 times
    slower than the dense one it precedes (0.8 ms against 0.3 ms per group),
    because a tie runs both.
23. Detected slot `length` can differ from the drawn length in the 12th
    digit (29.999999999994856 for 30).


## 2026-12-03 — Findings 1 to 4 fixed (ADRs 0086–0089)

The user asked for the first four of the 23 findings at the end of the entry
above: the ones that can give a wrong answer on an ordinary part. Claude did
them directly, without sub-agents, one stacked branch per ADR.

| Finding | ADR / branch | Result |
|---|---|---|
| 1 | 0086 `claude/adr-0086-min-web-axis-distance` | `min_web` measures two holes between their axis lines where they share a wall. Holes on one axis line have no web whatever their diameters (a cross hole through two walls of a clevis). Holes in different walls are not paired. A detected through hole records `length`, its wall's thickness, which the wall test needs. |
| 2 | 0087 `claude/adr-0087-dict-center-of-mass` | A placement, or a resolved mate, moves a dict publication's `mass_properties.center_of_mass` with its bounding box. ADR 0085 decision 5 is superseded for that key. |
| 3 | 0088 `claude/adr-0088-mate-frame-orientation` | A `{"position", "orientation"}` mate frame on a real shape means the `Location` with the same numbers, so the rotation it records is applied. |
| 4 | 0089 `claude/adr-0089-unique-check-ids` | `requirements.load_checks` rejects a file in which two checks share an id or an id is not a string or an integer. `cadx evaluate`, `sweep`, and `loop` exit 1 before anything runs. |

Notes on the work:

- **Finding 1 needed a new fact.** The obvious correction, measuring every
  parallel pair between axis lines, would have reported a false web between
  nearly aligned holes in the two walls of a channel, which the center
  distance passes only because the walls are far apart. Telling one wall
  from two needs each hole's extent along its axis, and a through hole
  recorded none. Hence `length`.
- **`min_web` got faster, and is still quadratic.** The rule computes each
  feature's center, axis, radius, and reach once instead of once per pair:
  0.52 s at 484 holes on one object (1.19 s before) and 9.1 s at 2,025
  (19.3 s before).
- **End-to-end probe.** A real clevis with a cross hole, a counterbore
  beside a plain hole in its floor, an arm mated through a rotated mapping
  frame, and a placed dict weight: `cadx run` records the ear holes with
  `length` 3.0; `cadx evaluate` reports one `min_web` violation, the
  counterbore to the plain hole at 4.0 mm (10 - 4 - 2), and nothing for the
  ears; the arm's box runs along Y with `placement.orientation` 90 about Z;
  the weight's center of mass is at `[105, 5, 5]`; and a requirements file
  with a repeated id exits 1 with no `checks.json`.

Behavior changes a user will see:

- `min_web` reports no web between coaxial holes of equal diameter, and
  reports a smaller web (the true one) between a hole and a neighbouring
  counterbore. A check that passed can now fail on that pair.
- A hole's `axis`, when present, must be three finite numbers on every
  `min_web` check; it used to be read only for a pair already too close.
- Every detected through `cylindrical_hole` has a new `length` key, so a
  `cadx compare` of a run from an older cadx against a new one shows each
  such hole as changed.
- A placed dict publication's center of mass moves by the placement
  position. A design that wrote it in assembly coordinates to work around
  the defect is moved twice.
- A mate whose frame is a mapping with a non-zero `orientation` rotates the
  part. Before, the part was left unrotated.
- A requirements file with a repeated id, or an id that is `null`, a
  boolean, a float, a list, or a mapping, is rejected. It used to evaluate.

Gate on the final source commit `402e31a`: `2416 passed in 505.57s` (extended
suite); fast suite `1830 passed, 27 skipped, 375 deselected in 66.24s`
blocked and `1830 passed, 586 deselected in 69.81s` unblocked; `ruff check
src tests` and `python3 -m mypy` (29 source files) clean. The extended
suite on the ADR 0086 commit alone was `2362 passed in 545.97s`.

Findings 5 to 23 of the entry above remain open. Found during this work, out
of scope, not fixed (proposals):

1. `min_web` compares every pair of holes on one object: 9.1 s at 2,025
   holes. A grid index over hole centers, as `compare` and the countersink
   lookup use, would make it near linear.
2. A hole with no axial span keeps the center distance in `min_web`. An
   authored hole that detection did not confirm (a sheet-metal hole authored
   in the flat frame) next to a counterbore still reports a web that is too
   large.
3. An entry without an `id` is reported as `check[<position>]`, which can
   equal an id another entry states; `compare` then rejects the
   `checks.json`.
4. The ids of a `parametric` check's sub-checks are not required to be
   unique.
5. A mapping placement on a real shape is an error (ADR 0081), while a
   mapping mate frame on a real shape is now applied (ADR 0088). The two
   forms could mean the same thing.

## 2026-12-03 — `min_web`: span from a stated thickness, and a pair index

The user asked for proposals 1 and 2 of the entry above.

| Proposal | Branch | Result |
|---|---|---|
| 2 | `claude/adr-0086-span-from-thickness` (ADR 0086, addendum 1) | A through hole with no `length` takes the stated material thickness as its axial span: the check's `thickness`, else the object's sheet metadata. `min_web` then measures it between axis lines where it shares a wall. The bounding-box thickness is never used for this. |
| 1 | `claude/fix-min-web-pair-index` | `min_web` tests only pairs whose centers are close enough to violate, found through a grid (`dfm._web_candidates`). The violations and their order are those of testing every pair. |

Notes on the work:

- **The example in proposal 2 was wrong.** It named a sheet-metal hole
  authored in the flat frame. A real bracket shows two cases, and the span
  is the problem in neither. Where the flat and folded frames agree on the
  base flange (`center_width=True`), detection confirms the authored holes,
  they gain `length`, and ADR 0086 already reported the 4.0 mm web to a
  counterbore. Where the frames differ (the default: the folded solid's
  width runs from `-width` to 0, the flat pattern's from `-width / 2`; and
  every flange past a bend), an authored hole and a detected bore are
  compared across two frames and no formula gives a meaningful web. That is
  the known limit `exclude_detected: true` exists for (ADR 0051). The
  addendum therefore changes dict-geometry designs, publications that
  detection did not confirm, and records from an older cadx.
- **The index bound.** A violating pair measured between centers has
  centers closer than `limit + 2R` (`R`: the largest half extent on the
  object). One measured between axis lines has an offset below that and an
  along-axis distance below `2H` (`H`: the largest reach); the two axes may
  differ by the parallel tolerance, which adds at most 1.42 % of the
  distance. So the centers are closer than `(limit + 2R + 2H) / 0.9858`,
  and a grid of cells that wide holds every candidate in adjacent cells.
  An object with fewer than 32 holes and slots, a cutoff that is not finite,
  or coordinates beyond 2^40 cells takes the full scan.
- **Independent fuzz.** The indexed rule against a copy of the pairwise
  rule on 2,000 random cases beyond the 40 in the suite (33 to 250 features
  on two objects, limits from -11 to 80 mm, stated thicknesses to 60 mm,
  tilted and missing axes, slots, missing centers and spans): 895,906
  violations compared, no difference in content or order.
- **Cost**, best of three, holes on a 10 mm grid on one object:

  | Holes | Hole length | Before | After |
  |---|---|---|---|
  | 484 | 10 mm | 0.52 s | 0.025 s |
  | 2,025 | 10 mm | 9.1 s | 0.11 s |
  | 8,100 | 10 mm | not run | 0.46 s |
  | 20,164 | 10 mm | not run | 1.17 s |
  | 2,025 | 100 mm | not run | 3.4 s |
  | 8,100 | 100 mm | not run | 16.0 s |

  The rule is linear in the holes of a plate. Deep holes widen the cutoff
  (a reach of 50 mm makes the cells 107 mm wide), so a thick block with
  thousands of holes is still slow.

Behavior changes a user will see:

- A `min_web` check that states `thickness`, or runs on a sheet-metal
  part, measures a published through hole that has an `axis` and no
  `length` between axis lines. It can report a smaller web than before, and
  no web for holes more than twice the thickness apart along their axis.
- When several features of one object are malformed, or a feature is
  malformed and the rule's limit cannot be resolved, the error may name a
  different one than before. Every malformed center or axis still fails
  the check.

Gate on the final source commit `0b37f09`: `2487 passed in 533.45s` (extended
suite); fast suite `1900 passed, 27 skipped, 376 deselected in 66.78s`
blocked and `1900 passed, 587 deselected in 75.41s` unblocked; `ruff check
src tests` and `python3 -m mypy` (29 source files) clean.

Found during this work, out of scope, not fixed (proposals):

1. On a folded sheet-metal part, `min_web` compares authored holes in the
   flat frame with detected holes in the folded frame. Without
   `center_width=True` the two frames disagree even on the base flange. A
   check could skip such pairs, or the inspector could mark a detected
   feature on a sheet part with its frame.
2. `min_web` on deep holes: the grid cutoff grows with the largest reach on
   the object. Indexing each hole by the cells its axis passes through
   would keep the cells near `limit + 2R`.
