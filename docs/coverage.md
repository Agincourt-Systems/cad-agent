# Coverage Rationale

The first feature branch uses contract-level tests around the CLI because the
CLI is the agent-facing interface. Those tests exercise:

- Project initialization.
- Design execution through a subprocess.
- Publication and feature capture.
- Artifact creation.
- Spatial inspection.
- Contact-sheet rendering.
- Requirement evaluation, including a failing check.
- Run-to-run comparison.
- Real end-to-end agent convergence with a parameterized build123d model,
  failed evaluation report, corrected run, passing evaluation, and comparison.
- Subprocess worker isolation, including runtime error capture, stdout/stderr
  capture, and timeout diagnostics.
- Requirement dimension ranges, topology checks, and AABB clearance checks.
- STEP-backed cylindrical-hole feature detection.
- Loop orchestration that fails once, invokes an external fixer command, passes
  on the second iteration, and records max-iteration failure.
- Exact BREP clearance checks from STEP exports.
- Planar datum, cylindrical boss, and simple obround slot feature detection.
- Headless shaded raster rendering from STL exports.
- Deduplication of automatically detected features against explicit
  publications, including the full `cadx init` starter flow passing its own
  requirements and preservation of unmatched explicit features.
- DXF flat-pattern export (ADR 0013): explicit `publish_flat` profiles and
  auto-flattened constant-thickness prisms emit SendCutSend-clean millimeter
  DXF, parsed back with `ezdxf` for outline/hole/units assertions; the
  prism-detector accept/reject decisions, the `flat_export_failed` (including the
  non-planar-profile guard) and `autoflatten_skipped` warning paths, the
  explicit/sheet-metal/non-solid auto-flatten skips, off-plane profile
  localization, and the `units:"mm"` field on every step/stl/glb/dxf export
  record.
- Assembly placement and cross-part checks (ADR 0014): `publish(..., placement=)`
  applied to real shapes and synthetic dict bboxes with the placement recorded on
  the spatial object; `feature_alignment` best-pair matching (pass and fail
  naming feature ids and offset, plus a missing-selector error) on detected
  bolt-pattern holes and synthetic features; `interference` via BREP intersection
  volume (overlap vs separated) and the AABB fallback with a `between` subset; and
  the dedup guard that keeps coaxial holes on different stacked parts distinct.
- Center of mass, inertia, and stability (ADR 0015): per-part `center_of_mass`
  (off-origin centroid) and `matrix_of_inertia` on real solids plus the
  kernel-free omission path; mass- and volume-weighted assembly aggregation and
  the mixed-density volume fallback; the `center_of_mass` check (point, region,
  object target, missing-assembly error); and the `stability` check (inside,
  outside with negative margin, tip-angle gating, degenerate support).
- Material density and per-part mass (ADR 0035): the `cadx.density` table lookup
  across spelling variants (canonical, forgiving, and the non-matching
  `"plastic"`/unknown/non-string cases); the runner join asserting explicit-density
  override, the `publish_part_meta` material join, the unknown-material
  `density_resolved=false` path; and end-to-end implied `metadata.density` +
  `mass_properties.mass` on a real solid plus the upgrade of assembly aggregation
  to mass-weighting.
- Assembly inertia aggregation (ADR 0036): closed-form two-box tensors, mass- and
  volume-weighted (g·mm² vs mm⁵), the parallel-axis transfer about an off-origin
  CoM, the omitted-when-a-part-lacks-a-tensor guard, and a real-geometry check
  against the box closed form.
- Inertia semantics (ADR 0037): the additive per-part `matrix_of_inertia_semantics`
  record (units mm⁵, unit-density geometric, part centroid, world axes at placed
  pose) paired with the unchanged bare-list tensor and absent without a kernel; and
  the assembly `inertia` block's `units`/`density` fields for both weighting regimes.
  Note the D-007 trap: `matrix_of_inertia` is unit-density geometric (mm⁵), not a
  mass moment — the semantics records make this machine-readable.
- Sheet-metal bends (ADR 0016): `bend()` developed-length arithmetic and flat
  profile, the 90° two-box folded envelope for both up and down directions, the
  non-right-angle rotated solid, input validation, the combined cut+bend DXF
  (parsed with `ezdxf` for per-layer entity counts and the bend-line location),
  the single aggregated `bends.json` across multiple bent parts, and the `bend`
  evaluate check (pass, fail, missing-table).
- BOM / manufacturing package (ADR 0017): `publish_part_meta` recorded into
  diagnostics; `cadx bom` deriving area (recorded flat-pattern area, including the
  bent-part unfolded area rather than the folded flange), hole count, and bbox;
  vendor grouping and totals; byte-identical CSV determinism; the no-metadata /
  no-STEP degrade path; an explicit `qty=0`; and the orphan-metadata warning.
- Manufacturability / DFM (ADR 0018): the `manufacturability` check's six rules
  (min_hole_diameter, min_slot_width, hole_to_edge, min_web, min_bend_radius,
  hole_to_bend) with pass and fail branches, offending-feature naming, warn
  severity not failing, explicit-thickness/factor limit resolution, the
  bbox-derived thickness axis for in-plane slot edge clearance, the unsourced
  min_web guard, and the unknown-rule skip.
- Real-geometry contact sheet (ADR 0019): the ISO panel embeds the real shaded
  raster (asserted by pixel signature — non-white fraction, color diversity, and
  blue-dominant hue), the manifest records the embedded panel source, and a
  synthetic dict design with no STL falls back to the placeholder with a
  `source is None` record.
- Parametric sweeps and documented check types (ADR 0020): the `parametric` check
  re-running a design across parameter sets with all-pass and out-of-range-fail
  aggregation, the failed-set `run_status` branch, the `cadx sweep` subcommand,
  the unchanged unknown-type `ValueError`, and the README check-type contract.
  The 2026-10-23 fix adds a design in a subdirectory that imports a sibling
  module (original run and swept snapshot both resolve it) and a failed set that
  carries the worker's error type and message.
- Assembly robustness (ADR 0021): the assembly center of mass aggregates physical
  `part`/`final` roles and excludes fixtures, and a mistyped `dimension`/`topology`
  target degrades to a graceful failed check instead of crashing the evaluation.
  AABB `clearance` follows the same rule (2026-10-23 fix): an unknown label and a
  reference without `obj.` each fail the check alone while a valid check in the
  same file still passes (`tests/test_graceful_evaluation.py`).
- Evaluator boundary (2026-11-24 review, `tests/test_evaluator_robustness.py`,
  kernel-free and in-process): ten malformed checks across eight check types
  each fail alone beside a passing check; an entry without `id`/`type` is
  reported by position; an unknown `type` still raises; numeric checks with no
  `equals`/`min`/`max`, an unknown DFM rule, and a tip-angle gate without
  `com_height` fail instead of passing; `interference` fails on an unreadable
  STEP and on a kernel error; the sweep directory stays under `sweeps/` for
  path-like check ids; `report.md` carries the error text.
- Duplicate labels (`tests/test_duplicate_label.py`): a repeated label raises
  in `publish` and `publish_sheet_metal` (one shared namespace), while
  `publish_flat` may reuse a part's label and `clear_registry` releases labels.
- Pose-independent feature detection
  (`tests/test_tilted_feature_detection.py`): through holes, a blind hole, a
  boss, and an obround slot keep their kind, size, and `through` flag under
  three non-principal placements, hole centers and axes follow the placement,
  and the principal-axis records are unchanged.
- Requirement validation (ADR 0060, `tests/test_requirements_validation.py`,
  kernel-free): each invalid key, missing key, wrong kind, and empty check
  fails alone and names the key; valid forms and annotations are accepted;
  parametric sub-checks are validated before any set runs; every README and
  starter example validates.
- Check expressiveness (ADR 0059, `tests/test_check_expressiveness.py`,
  kernel-free): `min`/`max` on `feature_count` and `feature_dimension`, the
  shared selector, `bend` scoped to one part, and the `interference` method
  and fallback reason.
- Parametric overlay (ADR 0058, `tests/test_parametric_overlay.py`): a set
  overlays the run's parameters in `evaluate` and `sweep`, including the
  kernel reproduction of the tilt case and a run directory with no recorded
  parameters.
- Input and exit contract (ADR 0061, `tests/test_input_exit_contract.py`,
  kernel-free): explicit, default, malformed, and non-mapping params files;
  `cadx evaluate` exit codes; accepted and rejected labels for all three
  publishers.
- Loop robustness (ADR 0062, `tests/test_loop_robustness.py`, kernel-free): a
  failed run reaches the agent with its diagnostics path, a render exception
  becomes a warning, and a sleeping agent is killed at the timeout.
- Render isolation (ADR 0063, `tests/test_render_view_isolation.py`): one
  forced failure per guard (view, section, raster, shot) leaves the other
  outputs and a `render_view_failed` warning; all forced failures give
  `error` and exit 1.
- Translucent compositing (`tests/test_translucent_overlay_crop.py`): the
  boxed composite is byte-identical to a full-canvas reference kept in the
  test file. Material hints (`tests/test_part_meta_material_hints.py`):
  whole-word matching, filled polymers, fiberglass, filled polycarbonate.
- Bend validity (ADR 0064, `tests/test_sheet_metal_bend_validity.py`): a grid
  over thickness, k-factor, radius, angle, and direction asserts `is_valid`
  on every accepted bend and a `ValueError` on every rejected one; bad keys,
  angles, and self-colliding chains raise with the bend index.
- Run comparison (ADR 0065, `tests/test_compare_runs.py`): added, removed,
  and changed objects, features, and checks from hand-built `spatial.json`
  files, plus two runs through the real CLI.
- Cylinder classification and merge (ADR 0066,
  `tests/test_cylinder_classification.py`, `tests/test_detected_fact_merge.py`,
  `tests/test_dfm_boss_vs_hole.py`): boss, blind hole, flange hole, and
  counterbore are classified by convexity and end probing; a confirmed
  publication gains detected facts; each DFM hole rule is tested with a
  blind hole and with a boss.
- Module layout (ADR 0067, `tests/test_module_layout.py`): after every `cadx`
  submodule is imported, each name in `cadx.__all__` is still the registry
  function.
- Kernel marking (ADR 0068, `tests/test_kernel_block.py`): an inner pytest
  session proves that `--block-kernel` fails an unmarked kernel test, skips a
  marked module, and blocks subprocesses that replace `PYTHONPATH`.
- Requirements file contract (ADR 0069,
  `tests/test_requirements_file_contract.py`,
  `tests/test_loop_requirements_preflight.py`): a missing, empty, check-free,
  unparsable, or non-mapping file, an unknown top-level key, and a unit other
  than `mm` are named errors for `evaluate`, `sweep`, and `loop`; nothing is
  written and the loop creates no run directory.
- Deep parametric overlay (ADR 0070, `tests/test_parametric_deep_overlay.py`):
  mappings merge to any depth; scalars, lists, `null`, and type changes
  replace; `base_params` is never mutated across sets.
- Null spatial lists (`tests/test_spatial_list_errors.py`): every check that
  reads `objects` or `features` names `spatial.json` when the list is null.
- Compare pairing (ADR 0071, `tests/test_compare_feature_pairing.py`):
  renumbered detected features pair by geometry, moved or resized ones fall
  back to their id, authored ids pair by id; the mixed case that can still
  mispair is pinned as it behaves.
- Vector validation (ADR 0072, `tests/test_vector_validation.py`): each
  boundary (alignment, compare, DFM web, placement, mates, synthetic bbox,
  `obj.<label>.center`) rejects a short, boolean, non-numeric, or non-finite
  vector by field name and keeps valid results unchanged.
- Conical features (ADR 0073, `tests/test_conical_feature_detection.py`,
  `tests/test_conical_feature_merge.py`): countersinks at 82 and 90 degrees,
  a chamfered boss, a full cone, tilted placements, `countersink_of`, the
  merge into a publication, and unchanged ids on parts without cones.
- Render outputs (`tests/test_render_stale_outputs.py`,
  `tests/test_render_small_canvas.py`): a view that produces nothing removes
  its earlier SVG; a canvas under 96 px is drawn unmirrored; a canvas without
  pixels raises.
- Run and loop inputs (ADR 0074, `tests/test_missing_design_file.py`,
  `tests/test_loop_input_failure.py`): a missing design is a named error with
  no run directory; a params, design, or requirements file broken in
  mid-loop is a failed iteration that an agent command repairs.
- True inside radius (ADR 0075,
  `tests/test_sheet_metal_true_inside_radius.py`,
  `tests/test_sheet_metal_bend_validity.py`,
  `tests/test_zero_radius_bend_detection.py`): the folded inside surface
  measures `inside_radius`; the flat pattern equals values captured before
  the change; holes land at their leg distance; a 226-case grid asserts
  `is_valid` or a `ValueError`; zero-radius bends are not detected as slots.
- Evaluator layout (ADR 0076, `tests/test_module_layout.py`): each evaluator
  module imports alone in a fresh interpreter, and the public names of
  `cadx.evaluate` evaluate a run.
- Run directory and evaluation entry (ADR 0078,
  `tests/test_missing_run_directory.py`,
  `tests/test_evaluation_entry_contract.py`,
  `tests/test_cli_spatial_list_errors.py`): a missing run directory or
  artifact is a named error for every subcommand, with nothing written; an
  unknown check type fails alone; a `parametric` check without sub-checks is
  invalid; a failed evaluation leaves no earlier `checks.json`; a malformed
  list in `spatial.json` gives no traceback from `bom`, `render`, or `shots`.
- Check inputs (`tests/test_mass_check_finite_records.py`,
  `tests/test_check_vector_inputs.py`, `tests/test_bend_check_clauses.py`,
  `tests/test_spatial_list_readers.py`): every record parses as strict JSON;
  a vector that is not three finite numbers is named; a bend row without a
  value does not match a clause on it.
- DFM countersinks (ADR 0079, `tests/test_dfm_countersink.py`): `hole_to_edge`
  and `min_web` measure a countersunk hole at its surface diameter, in both
  frames and through a real detection; plain holes keep their records.
- Compare pairing (ADR 0080, `tests/test_compare_displacement_pairing.py`,
  `tests/test_compare_malformed_spatial.py`): the pairing equals the
  exhaustive least-displacement optimum on 60 random groups; a rigid move, a
  widened plate, and a tie keep the id pairing; a group over the size limit
  pairs by id.
- Placement and k-factor (ADRs 0081 and 0082,
  `tests/test_placement_interpretation.py`, `tests/test_k_factor_bounds.py`):
  each uninterpretable placement fails the run and names the part; the
  k-factor bounds and the advisory warning reach `diagnostics.json`.
- Detection (`tests/test_cylinder_face_without_radius.py`,
  `tests/test_bore_end_topology.py`): a slot cut by a box and two cylinders
  equals the `SlotOverall` record; `through`, `depth`, and `countersink_of`
  are pinned for six bore types in two poses, and the face test agrees with
  the probes on every end.
- Strict JSON (ADR 0084, `tests/test_finite_artifacts.py`,
  `tests/test_finite_run_artifacts.py`, `tests/test_corrupt_artifact_json.py`,
  `tests/test_check_record_overflow.py`): every number position of every
  check type, generated from the schema table, rejects `.inf` and `.nan`;
  stdout and every written file parse with a parser that refuses `NaN`; a
  corrupt or non-finite artifact is a named error; a check whose result
  overflows fails alone.
- Malformed `spatial.json` entries and vacuous checks
  (`tests/test_spatial_list_entries.py`,
  `tests/test_interference_needs_a_pair.py`,
  `tests/test_parametric_snapshot_preflight.py`): each reader names the bad
  entry; an entry replaced after a first read is still checked; an
  `interference` check with no pair fails; a sweep that cannot run leaves
  the run directory as it was.
- DFM hole rules (ADR 0083, `tests/test_dfm_stepped_holes.py`,
  `tests/test_dfm_hole_to_bend_countersink.py`,
  `tests/test_dfm_off_axis_slot.py`): a counterbore is not a web; overlapping
  holes still are; `hole_to_bend` uses the countersink rim through a real
  bracket; a diagonal slot is measured at its true reach, through a real
  detection, and slots along an axis keep exact values.
- Placement of dict geometry (ADR 0085,
  `tests/test_dict_geometry_orientation.py`, `tests/test_mate_none_frame.py`,
  `tests/test_placement_is_null.py`): every rotated form is a named error or
  a `mate_failed` warning; five zero-orientation runs equal literals of the
  records before the change.
- Hole ends and slots (`tests/test_shaped_hole_bottom.py`,
  `tests/test_off_axis_slot_detection.py`, `tests/test_slot_pairing.py`,
  `tests/test_countersink_target_index.py`): 18 bottom and mouth shapes in
  two poses; slots rotated about the normal and compound; no pairing across
  two slots, a split hole, or rounded corners; the countersink index equals
  the pairwise search.
- Compare cost and inputs (`tests/test_compare_pass_one_index.py`,
  `tests/test_compare_sparse_assignment.py`,
  `tests/test_compare_malformed_checks.py`,
  `tests/test_compare_nonfinite.py`): the indexed candidate search equals the
  brute-force search on 255 cases; the sparse solver equals the dense one
  and an exhaustive search; a non-finite value in either run's files stops
  the command naming the file and path.
- Web between holes (ADR 0086, `tests/test_dfm_min_web_axis_distance.py`):
  coaxial bores in two walls, a counterbore beside a hole, a tilted pair,
  and steps of neighbouring counterbores, on records and on a real channel
  and plate; ten kinds of pair without a span or parallel axes keep the
  center distance; only a through hole gains `length`.
- Span from a stated thickness and the pair index (ADR 0086 addendum 1,
  `tests/test_dfm_min_web_thickness_span.py`,
  `tests/test_dfm_min_web_pair_index.py`): a published through hole takes
  the check's or the sheet's thickness on either face or at mid-depth; the
  bounding-box thickness, an unusable sheet thickness, and holes the rule
  does not cover are pinned; a real bracket reports the true web. The
  indexed rule equals a copy of the pairwise rule on 40 random cases, at
  cell boundaries, with coordinates too large for a grid, and with
  unhashable sources; 1,600 holes test under 3 % of their pairs.
- Dict center of mass (ADR 0087, `tests/test_dict_center_of_mass.py`): the
  point moves with the box for every placement form and for a synthetic
  mate, through `cadx run` to the assembly center of mass; an unplaced dict
  and the other mass properties are pinned unchanged; eight malformed
  values name the part and field.
- Mapping mate frames (ADR 0088,
  `tests/test_mate_frame_mapping_orientation.py`): five rotated frames give
  the record the `Location` spelling gives, to 1e-9; one pose is checked by
  hand; frames without a rotation are pinned unchanged.
- Check ids (ADR 0089, `tests/test_unique_check_ids.py`): repeats, `7`
  against `"7"`, and six id types are rejected by position through
  `load_checks`, `evaluate`, `sweep`, and `loop`; an accepted file gives a
  `checks.json` that `compare` reads.

Known gaps:

- The E2E loop covers parameter correction, but not autonomous source-code
  patching by an external agent process.
- The worker is process isolation, not a hardened OS sandbox.
- Default clearance checks use AABB distance; exact BREP clearance requires
  `method: exact` and per-object STEP exports.
- Automatic feature detection covers planar datums, cylindrical and conical
  holes and bosses (full revolutions only), and simple obround slots; other
  feature kinds still require explicit publication.
- `cadx loop` tests use a local fixer command, not a real coding-agent
  invocation.
- Slot detection is limited to paired partial cylindrical end faces.
- Shaded raster rendering is a simple software renderer, not photorealistic.
- The sheet-metal folded solid (ADR 0075) is drawn at the stated inside
  radius with the straight legs at their stated lengths, so its volume
  exceeds the blank's by `(0.5 - k_factor) * thickness` per radian of bend
  per unit of `thickness * width` (0.39 % on a 40 x 25 mm L at k 0.44). Mass
  is computed from the folded solid.
- The contact sheet (ADR 0019) embeds the real shaded raster in the ISO panel
  only; the orthographic/section panels stay placeholders because no SVG
  rasterizer is available headless (the real SVG projections exist as standalone
  artifacts). A dimensioned per-part drawing is future work.
- The `symmetry` and `visual` requirement check types remain unimplemented (ADR
  0020); such a check fails with "specified but not implemented" (ADR 0078).
- `cadx compare` pairs a group of more than 2,500 leftover detected features
  by id (ADR 0080 addenda), so the renumber-and-move case is still misread
  there.
- Dict geometry is translated only; a rotation is an error (ADR 0085).
- `min_web` measures a hole with no recorded axial span and no stated
  thickness between centers, compares flat-frame and folded-frame holes on
  a folded sheet part, and slows down with deep holes (LOG 2026-12-03).
- A hole whose closing face is a B-spline or a general surface of revolution
  is judged by the end probes alone (LOG 2026-12-02).

The remaining gaps are acceptable at the end of ADR 0020 — which closes the
sheet-metal/SendCutSend deficiencies D1-D9 (DXF flat export, assembly placement
and alignment/interference, center of mass and stability, sheet-metal bends, BOM,
DFM, real contact sheet, and parametric sweeps) on top of the ADR 0001-0012
harness — because each is a documented approximation or a feature scoped to a
later need (`symmetry`/`visual`, hardened sandboxing, agent-driven source
patching, a non-convex stability footprint), not a correctness gap in what is
implemented.
