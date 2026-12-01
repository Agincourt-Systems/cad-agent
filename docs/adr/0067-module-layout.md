# ADR 0067 — Module layout: rename `cadx/publish.py`, split `runner.py`, one home for shared helpers

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-11-24 full code review, proposals 16 and 17;
  LESSONS.md, 2026-07-24

## Motivation

**Name collision (proposal 16).** `cadx/__init__.py` re-exports the authoring
function `publish` from `cadx.registry`. The module `src/cadx/publish.py`
(the apexmesh export behind `cadx publish`, ADR 0029) has the same name.
Importing a submodule binds it as an attribute of its package, so after
`import cadx.publish` the attribute `cadx.publish` is the module, and
`from cadx import publish` in a design returns a module instead of the
function. Whether a design works then depends on what else the process
imported first. `tests/test_density_unit_contract.py` already works around it
by importing from `cadx.registry`.

**One module, five concerns (proposal 17).** `src/cadx/runner.py` is 1,537
lines. It holds placement and mate resolution, mass properties and material
density, part-record normalization, STEP/STL/GLB and DXF exports, and the
subprocess control behind `run_design`. `src/cadx/worker.py` imports 12
underscore-prefixed names from it, and `evaluate.py` imports `_RULES` from
`dfm.py`. A private name used by another module is not private, and the
coupling is invisible to a reader of either side.

**Duplicated helpers.** A grep on master at 515cf23 finds four copies of
`_resolve_export_path` (`bom`, `evaluate`, `inspector`, `renderer`), three of
`_object_index` (`compare`, `dfm`, `evaluate`), and two each of
`_point_segment_distance` (`dfm`, `evaluate`) and `_vector_from` (`inspector`,
`runner`). The review counted five copies of `_resolve_export_path`; one was
removed before this ADR.

## Decision

1. **Rename `cadx/publish.py` to `cadx/apexmesh.py`.** The module plans and
   executes an export of a run directory to the apexmesh hub, so the name of
   the external system describes it. Every public authoring function in
   `cadx.__all__` is a verb (`publish`, `publish_flat`, `mate`, ...), and a
   noun naming an outside service cannot plausibly become one. The CLI
   subcommand stays `cadx publish`. This is a breaking change for any code
   that imports `cadx.publish` as a module; no shim under the old name is
   possible, because the shim would be the collision. `cli.py` and
   `tests/test_publish.py` import the new path.

2. **Split `runner.py` by concern.** Each new module has one responsibility.
   Function bodies move verbatim; only imports and names change.

   | Module | Responsibility | Public names | Private names that moved with it |
   |---|---|---|---|
   | `cadx/placement.py` | assembly placement and mate resolution (ADRs 0014, 0024, 0025, 0038, 0048, 0053, 0054) | `placed_object`, `placement_position`, `placement_record`, `placement_rotation`, `resolve_mates` | `_apply_inverse_rotation`, `_location_from`, `_mate_frames`, `_mate_pose`, `_mate_placement`, `_world_axis`, `_KINEMATIC_KINDS`, `_mate_frame_export`, `_pose_range_warnings`, `_own_placement_is_nonidentity` |
   | `cadx/mass.py` | mass properties, inertia tensors, material density (ADRs 0015, 0035, 0037, 0045, 0047, 0056) | `mass_properties`, `apply_material_density`, `apply_link_frame_inertia_mass` | `_rotate_inertia_to_body` |
   | `cadx/normalize.py` | registry publication to the JSON object record in `diagnostics.json` | `normalize_published` | `_normalize_bbox`, `_shape_method`, `_count_selector`, `_translate_bbox` |
   | `cadx/exports.py` | per-part and assembly STEP/STL/GLB, DXF flat patterns, sheet-metal DXF, bend table (ADRs 0013, 0016, 0023) | `export_build123d_object`, `export_assembly`, `export_flats`, `auto_export_flats`, `export_sheet_metal`, `export_bend_table` | `_reference_face`, `_flatten_to_xy`, `_write_dxf`, `_auto_flat_profile`, `_profile_area`, `_flat_export_record` |
   | `cadx/runner.py` | process control: load and execute the design, spawn the worker, write parent-side failure diagnostics | `run_design` (unchanged), `execute_design`, `runtime_metadata` | `_load_module`, `_stream_text`, `_base_diagnostics`, `_write_worker_failure`, `_attach_captured_streams`, `_payload_from_diagnostics` |

   One local variable changes name: `normalize_published` held the placement
   record in a local called `placement_record`, which would shadow the newly
   public function of that name and raise `UnboundLocalError`; it is now
   `recorded_placement`. In `mass.py`, the locals called `mass_properties`
   in the two `apply_*` passes shadow the module function of that name; they
   never call it, so they are left as they were.

   `execute_design` stays in `runner.py` because loading and executing the
   design source is the process boundary that `run_design` manages; the
   worker calls it inside the child process.

3. **A name that crosses a module boundary is public.** The rule is "used by
   another `cadx` module", not "used by a test". A name used only inside its
   module keeps its underscore even when a test imports it
   (`_own_placement_is_nonidentity`, `_flatten_to_xy`, `_auto_flat_profile`).
   `dfm._RULES` becomes `dfm.RULES`, because `evaluate.py` reads it.
   After this ADR no module in `src/cadx/` imports an underscore-prefixed name
   from another `cadx` module.

4. **`cadx.runner.run_design` keeps its path and signature.** `cli.py`,
   `loop.py`, `evaluate.py`, and the tests import it there. No other
   re-export alias is left in `runner.py`. Tests that imported a moved name
   import it from its new module.

5. **One home for shared helpers: `cadx/shared.py`.** It holds
   `resolve_export_path`, `object_index`, `point_segment_distance`, and
   `vector_from`, and every former copy is replaced by an import. The copies
   were compared before merging:

   - `_resolve_export_path`: the four copies return the same path for every
     input (`bom` tests `exists() or is_absolute()` in one expression, the
     others in two `if`s). Merged.
   - `_point_segment_distance`: the two copies perform the same floating-point
     operations in the same order (`evaluate` names the intermediates `t`,
     `cx`, `cy`). Merged.
   - `_vector_from`: identical bodies. Merged.
   - `_object_index`: `dfm` and `evaluate` key objects by `label`; `compare`
     keys them by `id` (`obj.<label>`). These differ in behavior, so only the
     two label-keyed copies merge into `shared.object_index`, and the
     `compare` copy is renamed `compare._object_index_by_id`.

   Other same-named private functions were checked and left alone, because
   they are not copies: `_step_exports` (`inspector` skips the assembly
   export and takes the diagnostics; `renderer` keeps it and reads the file),
   `_dot` (`inspector` sums any-length lists with `sum`, `renderer` multiplies
   3-tuples), and `_normalize` (`density` normalizes a material name,
   `renderer` a vector).

   A plain name (`shared`, not `_shared`) is used so that importing from it
   is visibly an import of public names.

6. **No behavior change.** Record output, artifact contents, warning and
   error text, and CLI behavior are identical. Comments and docstrings change
   only where they name a function that was renamed or a location that moved.

## Options considered

- **Module name for the apexmesh export.** `apexmesh_publish.py` (suggested by
  the review) keeps the verb `publish` in the name; a future
  `cadx.publish_*` helper is unlikely to collide with it, but the name mixes
  the authoring verb into a module that is not authoring. `hub.py` is vague.
  `apexmesh.py` was chosen (decision 1).
- **Keep the rename but add `cadx/publish/` as a package alias.** Rejected:
  any submodule named `publish` rebinds the attribute.
- **Move `execute_design` into `worker.py`.** It is only called there. Kept in
  `runner.py` so that the worker remains a thin entry point and the design
  loading code sits next to the process control that documents its contract.
- **Split exports and DXF flattening into two modules.** The DXF writer is
  shared by explicit flats, auto-flatten, and sheet metal, and the 3D
  exporters share the error-record shape. One `exports.py` of about 450 lines
  keeps one concern (writing files from published geometry).
- **Put `resolve_export_path` in `files.py`.** `files.py` already holds run
  directory I/O, so it fits there, but splitting the shared helpers across two
  modules would make the next duplicate harder to find.
- **Re-export moved names from `runner.py`.** Rejected: aliases would keep the
  old coupling alive and hide which module owns a function.

## Success criteria

- A test fails before decision 1 and passes after it: in one process, after
  every `cadx` submodule has been imported, `cadx.publish` is still the
  registry function and `from cadx import publish` returns it. The same holds
  for every name in `cadx.__all__`.
- The full suite passes with the pre-ADR test count (846 collected at
  515cf23) plus the new tests.
- `grep -n "def .*resolve_export_path\|def .*object_index\b\|def .*point_segment_distance\|def .*vector_from"`
  finds one definition of each merged helper, in `shared.py`.
- `runner.py` holds only process control (decision 2 table).
- No `from cadx.<module> import _<name>` in `src/cadx/`.

## Failure criteria

- For the same designs, any changed byte in `diagnostics.json`,
  `spatial.json`, `checks.json`, `report.md`, `bom.*`, SVG, PNG, or STL
  outputs, or in CLI stdout, other than traceback frames. Traceback frames
  name source files, line numbers, and functions, so a move changes them by
  construction (for example `_execute_design` becomes `execute_design`).
  DXF, STEP, and GLB files embed timestamps and GUIDs and differ between two
  runs of the same code; they must differ only in the same way.
- A test assertion changed for any reason other than an import path.
- A re-export alias other than `run_design` left in `runner.py`.

## After Action Report

Measured on branch `opus/adr-0067-module-layout`, 2026-12-01.

- **Collision test.** `tests/test_module_layout.py` (2 tests) failed 2 of 2
  before the rename: after importing every submodule, `from cadx import
  publish` returned `<module 'cadx.publish'>`. Both pass after it.
- **Full suite.** 848 collected (846 at 515cf23 plus the 2 new tests):
  `1 failed, 847 passed in 743.58s`. The failure,
  `test_detected_fact_merge.py::test_starter_holes_get_an_axis_and_feature_alignment_evaluates`,
  is a defect of 515cf23, not of this ADR: the test expects `cadx evaluate`
  to exit 0 on a failing check, which ADR 0061 changed to exit 1. The same
  command gives exit 1 and the same `checks.json` on 515cf23 source. Master
  fixed the test in ca5d3a3, after this branch was cut.
- **No behavior change.** A fixed script (`cadx init`, run, evaluate, bom,
  render of the starter; an assembly with revolute and prismatic mates, a
  range warning, an own-placement warning, synthetic and orphan mates,
  explicit and auto flats, sheet metal, materials, and a toleranced feature;
  a mate cycle, a missing joint, and a part labeled `assembly`; a raising
  design; a result-only design; a missing source; a missing params file;
  compare; sweep) was run on f2365d5 and on the final code. Every JSON,
  YAML, Markdown, CSV, SVG, PNG, and STL file and all CLI stdout were
  byte-identical except traceback frames (line numbers, and
  `_execute_design` now `execute_design`). DXF, STEP, and GLB files differed
  only in timestamps and GUIDs, exactly as two runs of the final code differ
  from each other. A separate check confirmed that each of the 46 top-level
  definitions taken from `runner.py` is verbatim apart from the renames and
  the one local variable named in decision 2.
- **One definition per merged helper.** The grep finds `vector_from`,
  `resolve_export_path`, `object_index`, and `point_segment_distance` once
  each, in `shared.py`.
- **runner.py** is 225 lines (from 1,537) and holds only the process-control
  functions in the decision 2 table.
- **No private cross-module imports.** No `from cadx.<module> import _<name>`
  remains in `src/cadx/`; `worker.py` imports only public names. No
  exception was needed.

Residuals: `tests/test_density_unit_contract.py` still carries a comment
explaining the old shadowing; its `cadx.registry` import remains correct.
