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
  directory I/O, so it fits there, but the brief asks for one home for the
  shared helpers; splitting them across two modules would make the next
  duplicate harder to find.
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

- Any changed byte in `diagnostics.json`, `spatial.json`, exports, warnings,
  errors, or CLI output for the same design.
- A test assertion changed for any reason other than an import path.
- A re-export alias other than `run_design` left in `runner.py`.
