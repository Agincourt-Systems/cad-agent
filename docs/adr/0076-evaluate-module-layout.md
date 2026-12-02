# ADR 0076 — Module layout: split `evaluate.py` by check family

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, second 2026-12-01 entry, proposal 5 (B5); ADR 0067

## Motivation

`src/cadx/evaluate.py` is 1,972 lines at 555d813, the largest module in
`cadx`. ADRs 0058 to 0060, 0069, 0070, and 0072 each added to it. It holds
five concerns: the requirements-file and per-check key tables with their
validator (ADR 0060, 0069), the resolution of spatial references and numeric
clauses that every check uses, the check implementations (twelve check
types), the parameter-set runs behind the `parametric` check (ADR 0039, 0058,
0070), and the orchestration (`evaluate_run`, `sweep_run`, the per-check
failure boundary, dispatch, and `report.md`). A reader who wants to change one
check type must page through the other eleven and the validator. ADR 0067
split `runner.py` for the same reason.

## Decision

1. **Pure move.** Function and class bodies move verbatim. Only imports and
   names change. No check record, message, exit code, or artifact changes.
   A defect found while moving is reported, not fixed.

2. **Modules.** The grouping follows the call graph: each check module holds
   one check family and the private helpers only that family calls; a helper
   called by two families lives in `check_refs.py`.

   | Module | Responsibility | Public names | Private names that moved with it |
   |---|---|---|---|
   | `cadx/check_refs.py` | numeric clauses and spatial-fact resolution shared by the checks | `AXIS_INDEX`, `numeric_expectation`, `numeric_status`, `SpatialFactsError`, `spatial_list`, `checked_object_index`, `resolve_dimension`, `unit_vector` | `_within_tolerance`, `_LIST_NOUNS` |
   | `cadx/requirements.py` | requirements file and per-check key tables, validator (ADRs 0060, 0069) | `UnsupportedCheckType`, `validate_check`, `load_checks` | `_KIND_NAMES`, `_Schema`, `_NUMERIC_CLAUSES`, `_EXPECTATION`, `_SELECTOR`, `_RULE_BASE`, `_RULE_EXTRA`, `_SUB_CHECK`, `_DFM_RULE`, `_CHECK_SCHEMAS`, `_REQUIREMENTS_SCHEMA`, `_kind_problem`, `_schema_problems`, `_item_problems` |
   | `cadx/object_checks.py` | checks on published objects and their exports: `dimension`, `topology`, `clearance` (aabb and exact), `interference`, `bend` | `check_scalar_target`, `check_clearance`, `check_exact_clearance`, `check_interference`, `check_bend` | `_resolve_dimension_or_error`, `_scalar_or_error`, `_part_frame_target`, `_aabb_clearance`, `_label_from_ref`, `_step_export_index`, `_exact_clearance_failure`, `_aabb_overlaps`, `_interference_objects` |
   | `cadx/feature_checks.py` | `feature_count`, `feature_dimension`, `feature_alignment` | `check_feature_count`, `check_feature_dimension`, `check_feature_alignment` | `_feature_selector`, `_select_features`, `_resolve_features`, `_vector3`, `_axis_alignment` |
   | `cadx/mass_checks.py` | `center_of_mass`, `stability` | `check_center_of_mass`, `check_stability` | `_resolve_center_of_mass`, `_convex_hull`, `_point_in_polygon`, `_signed_margin` |
   | `cadx/view_cone.py` | `view_cone` (ADR 0052) | `check_view_cone` | `_view_cone_error`, `_resolve_point`, `_bbox_test_points`, `_segment_intersects_aabb`, `_point_in_cone`, `_view_cone_target_points` |
   | `cadx/parametric.py` | parameter-set runs for the `parametric` check (ADRs 0039, 0058, 0070) | `run_param_set`, `recorded_params`, `overlay_params`, `joint_limit_violations`, `sweep_dir_name` | none |
   | `cadx/evaluate.py` | orchestration: per-check boundary, dispatch, `parametric` aggregation, `report.md`, `evaluate_run`, `sweep_run` | `evaluate_run`, `sweep_run` (plus the re-exports in decision 4) | `_check_parametric`, `_evaluate_check`, `_dispatch_check`, `_run_relative`, `_existing_artifacts`, `_write_report` |

   `_check_parametric` stays in `evaluate.py` because it evaluates each
   set's sub-checks through `_evaluate_check`. Moving it out would need either
   an import of `evaluate.py` (a cycle) or a new callback parameter (a
   signature change).

   `check_refs.py` imports only `cadx.shared`. The check modules import
   `check_refs.py` and `cadx.shared`; `requirements.py` imports `cadx.dfm`
   and `cadx.files`; `parametric.py` imports `cadx.files` and, inside a
   function as before, `cadx.runner`. `evaluate.py` imports all of them and
   none of them imports `evaluate.py`.

3. **A name that crosses a module boundary is public** (ADR 0067 decision 3).
   Moving a helper across the boundary drops its leading underscore. Four
   names change by more than the underscore:

   - `_object_index` becomes `check_refs.checked_object_index`. The plain
     name `object_index` is already `cadx.shared.object_index`, which this
     function wraps with a list check (`SpatialFactsError`); two public
     functions of one name with different behavior is the hazard ADR 0067
     removed from `compare.py`.
   - `_base_params` becomes `parametric.recorded_params`, and
     `_range_violations` becomes `parametric.joint_limit_violations`.
     `_check_parametric` has locals named `base_params` and
     `range_violations`, which would shadow the public names and raise
     `UnboundLocalError` (the case ADR 0067 met in `normalize_published`).
     Renaming the function leaves the function body that uses the local
     unchanged.

   No module in `src/cadx/` imports an underscore-prefixed name from another
   module after this ADR.

4. **`cadx.evaluate` keeps every name other code imports from it.** `cli.py`,
   `loop.py`, and the tests import `evaluate_run`, `sweep_run`, `load_checks`,
   and `_evaluate_check`; ADR 0060 and the docstrings name
   `UnsupportedCheckType` and `SpatialFactsError` as the evaluator's
   exceptions. `evaluate.py` uses all of
   these itself, and an `__all__` lists the public ones, so the re-export is
   explicit rather than incidental. A private name a test imports from
   `cadx.evaluate` and that moved (`_check_bend`, `_overlay_params`,
   `_validate_check`) is not re-exported: the test's import line names the
   defining module and the new public name, aliased to the old local name so
   the test body is unchanged. One rule for all three.

5. **No behavior change, verified two ways.** The existing suites are the
   test. In addition, a script outside the repository parses `evaluate.py`
   at 555d813 and every resulting module, normalizes each top-level function,
   class, and assignment (docstrings removed, the decision 3 renames applied,
   leading underscores stripped from every identifier), and compares the
   syntax trees.

## Options considered

- **One new module only (the validator).** Leaves `evaluate.py` at about
  1,650 lines, still the largest module; the brief's target is about 700.
- **A `cadx/checks/` package.** ADR 0067 kept flat modules; a package adds an
  import level for seven modules and an `__init__` that would invite
  re-exports.
- **Clearance and interference in their own module, scalar targets and bend
  in another.** Each would be under 150 lines; `_label_from_ref` and
  `_step_export_index` would cross a boundary and become public. One
  `object_checks.py` (about 450 lines) keeps them private.
- **Put `unit_vector` in `cadx/shared.py`.** It is shared only by checks;
  `shared.py` holds helpers that were duplicated across unrelated modules.
- **Move `_check_parametric` to `parametric.py` with `_evaluate_check`
  passed in.** Changes a signature and the call site; rejected by decision 1.
- **Re-export the moved private names from `cadx.evaluate`.** Keeps a
  coupling that hides which module owns a function (ADR 0067 rejected the
  same alias in `runner.py`).
- **Rename the locals instead of the functions** (decision 3). ADR 0067 did
  that for one local; here it would change four lines of
  `_check_parametric` against one call site per renamed function.

## Success criteria

- Every resulting module is under about 700 lines.
- The syntax-tree comparison shows no difference beyond the renames of
  decision 3 and import changes.
- No existing test assertion changes; only the three import lines of
  decision 4 change in tests.
- The fast suite, every test file that imports `cadx.evaluate` or runs
  `cadx evaluate`, `cadx sweep`, or `cadx loop` (kernel files included),
  `ruff check src tests`, and `python3 -m mypy` pass.
- No `from cadx.<module> import _<name>` in `src/cadx/`; no module imports
  `cadx.evaluate` except `cli.py` and `loop.py`.

## Failure criteria

- Any check record, message, `report.md` line, or exit code changes.
- A monkeypatch in the tests stops reaching the code it patched.
- An import cycle, or a check module importing `evaluate.py`.

## After Action Report

Measured on branch `opus/adr-0076-evaluate-module-layout`, 2026-12-01.

- **Line counts.** `evaluate.py` 1,972 lines before; after: `check_refs.py`
  120, `requirements.py` 324, `object_checks.py` 477, `feature_checks.py`
  228, `mass_checks.py` 171, `view_cone.py` 297, `parametric.py` 121,
  `evaluate.py` 345. Every module is under 700 lines; the largest in
  `cadx` is now `renderer.py` (1,200).
- **Syntax-tree comparison.** A script kept outside the repository parses
  `evaluate.py` at 555d813 and the eight modules, removes docstrings, applies
  the three decision 3 renames to the old side, strips leading underscores
  from every identifier on both sides, and compares `ast.dump` of each
  top-level function, class, and assignment by name. Result: 75 of 75 old
  definitions are identical, none is missing or duplicated, and the only new
  definition is `evaluate.__all__`. The script also lists old identifiers
  that stripping would conflate (`_object_index`/`object_index`,
  `_base_params`/`base_params`, `_range_violations`/`range_violations`, all
  three covered by the renames) and checks each new function for a local
  that shadows a module-level name it reads (none). A negative control (one
  changed default in `check_interference`) is reported as a difference.
  The modules were generated by a second script that copies each
  definition's source lines and its preceding comments verbatim and applies
  the renames by word-boundary substitution; afterwards only three docstrings
  and one comment were edited, to name `cadx.evaluate._evaluate_check` and
  `object_checks._resolve_dimension_or_error` at their new locations.
- **Tests.** No assertion changed; three test import lines changed as in
  decision 4. Two tests were added to `tests/test_module_layout.py`: each of
  the eight modules imports alone in a fresh interpreter (8 parametrized
  cases; the 7 for new modules fail on 555d813 source), and the names
  imported from `cadx.evaluate` evaluate a synthetic run, catch
  `UnsupportedCheckType` raised from `requirements.py`, and keep the
  `SpatialFactsError` message (passes on both, a regression guard).
- **Suites.** Fast suite 715 passed, 22 skipped (706 before plus the 9 new
  cases). The 36 test files that import `cadx.evaluate` or run
  `cadx evaluate`, `cadx sweep`, or `cadx loop`, kernel tests included:
  507 passed in 605 s. `ruff check src tests` and `python3 -m mypy` are
  clean.
- **Monkeypatches.** No test patches a name on `cadx.evaluate`; the patches
  of `evaluate_run` and `run_design` are on `cadx.loop` and unaffected. Two
  kernel tests patch `build123d.import_step`, which `object_checks.py`
  imports inside the function at call time as `evaluate.py` did. With the
  patch line removed both fail
  (`test_check_expressiveness.py::test_interference_with_every_step_reports_exact`,
  `test_evaluator_robustness.py::test_interference_fails_when_an_intersection_raises`);
  with it both pass.
- **Imports.** No `from cadx.<module> import _<name>` in `src/cadx/`; only
  `cli.py` and `loop.py` import `cadx.evaluate`; no new module imports it.

Residuals: `docs/specs/ca-sheet-metal-fixes.md` still places
`_aabb_clearance` in `evaluate.py` (it is now in `object_checks.py`).
