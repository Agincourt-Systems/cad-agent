# ADR 0068 — Fast suite, ruff, and mypy

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 code review, proposal 18

## Motivation

`AGENTS.md` requires a fast suite that gates each logical unit of work and a
separate extended suite for slow tests. The project has one suite of about 870
tests that takes 11 to 40 minutes on fjord. Nearly all of that time is spent in
the CAD kernel (build123d over OCP): building solids, exporting STEP, and
spawning `cadx run` subprocesses that import the kernel. Many tests exercise
only the YAML, JSON, and check logic and need none of it, but there is no way
to run them alone. The project also has no linter and no type checker, so
unused names, shadowed loop variables, and wrong-type calls reach review.

## Decision

1. **Marker.** A registered pytest marker `kernel` marks every test that needs
   the CAD kernel: a test that imports build123d or OCP in-process, or that
   spawns a `cadx` run (or a command that runs one, such as `loop` or `sweep`)
   of a design that does. A file whose every test needs the kernel uses a
   module-level `pytestmark = pytest.mark.kernel`; a mixed file marks single
   tests. `--strict-markers` is in `addopts`, so a misspelled marker is a
   collection error.
2. **Suites.** The fast suite is `python3 -m pytest -m "not kernel"
   --block-kernel`. The extended suite is the full `python3 -m pytest`.
   README "Development" lists both with test counts and measured times.
   `--block-kernel` is part of the fast-suite command, not only its proof:
   with the kernel installed, every `cadx` subprocess imports build123d
   (about 2 s) through the guarded `from build123d import ...` probes in
   `src/cadx/runner.py` even for a synthetic design, which makes the same 510
   tests take about 6 minutes instead of 42 s. Blocked, those probes take
   their kernel-free fallback branch; the kernel branch stays covered by the
   extended suite.
3. **Proof of marking.** `tests/conftest.py` adds the option
   `--block-kernel`. It writes a shim directory whose `build123d` and `OCP`
   packages raise `ImportError`, puts it first on `sys.path`, prepends it to
   `PYTHONPATH` in `os.environ`, and prepends it to the `PYTHONPATH` of every
   `subprocess.Popen` call that passes its own `env` (many tests replace
   `PYTHONPATH` with `src/`, which would otherwise drop the shim). The shim
   reaches the `cadx.worker` subprocess through inheritance. In this mode:
   - a test that is not marked `kernel` and skips because a kernel import was
     blocked (`pytest.importorskip`) is reported as failed, so an unmarked
     kernel test cannot hide as a skip;
   - a test module that cannot be imported because the kernel is blocked is
     reported as skipped only if it declares the module-level `kernel` mark;
     otherwise it stays a collection error.
   The fast suite must pass with `--block-kernel`.
   A module whose import fails only because a test was not split (a
   mid-module `importorskip("build123d")` that also skipped the kernel-free
   tests above it) is split: the module-level skip becomes a per-test mark
   and an in-test `importorskip`, so the kernel-free tests run in the fast
   suite. Nine files had that shape.
4. **Inverse check.** Run the marked tests with the kernel blocked; a marked
   test that passes does not need the kernel and is unmarked. A module-marked
   file whose import needs the kernel cannot be run blocked, so it is checked
   with a variant shim (scratch copy only) whose `build123d` imports but whose
   every attribute is a dummy that raises when used. Tests that pass under it
   are unmarked if they also pass under the real `--block-kernel`. Marks stay
   per function: a parametrized test whose cases split (the ADR 0064 bend grid,
   40 of 148 cases kernel-free) stays marked whole.
5. **Second marker.** Only if a kernel-free test is slow for another reason
   and the fast suite misses its time budget because of it. None is added
   speculatively.
6. **Tool dependencies.** A `dev` optional-dependency group in
   `pyproject.toml` declares `ruff` and `mypy`; their configuration lives in
   `pyproject.toml`.
7. **Ruff rule set.** `E` and `W` (pycodestyle) without the pure-formatting
   classes, `F` (pyflakes), and `B` (bugbear). No `ruff format` and no import
   sorting in this ADR: a mass reformat would bury real changes and conflict
   with the parallel restructuring of `src/cadx/`. Line length matches the
   code. `ruff check tests` is clean in this ADR; `src/` is fixed in a
   follow-up phase after the restructuring merges.
8. **Mypy.** Checks `src/cadx` with `check_untyped_defs`,
   `warn_unreachable`, `warn_unused_ignores`, and `warn_unused_configs`.
   Packages without type information are listed by name in one
   `[[tool.mypy.overrides]]` with `ignore_missing_imports`, not a global
   ignore, so a new untyped import is an error until someone decides about
   it. The list is what mypy actually reports: `OCP.*` (no stubs), `PIL`
   (Pillow ships types only from 10.x; the floor is 9.0), and
   `apexmesh_client` (the ADR 0029 publish backend). build123d and ezdxf ship
   `py.typed` and are checked, so they are not listed. Errors are counted,
   not fixed, in this phase.

## Options considered

- **Marker name.** `kernel` (chosen) names the dependency, which is what
  decides speed. `slow` names a symptom and invites marking by feel.
- **Proof by uninstalling build123d.** Needs a second environment; fjord has no
  venv. The shim does the same per session with no install.
- **Shim via `PYTHONPATH` only.** Fails: 56 test files build their own
  subprocess `env` with `PYTHONPATH` set to `src/` only. Editing each file to
  preserve the inherited path would touch 56 files for a test-mode concern;
  wrapping `Popen` in blocked mode catches all of them and any future helper.
- **Separate test directories for fast and slow tests.** Moves files and breaks
  history; a marker is enough.
- **pyright instead of mypy.** Needs Node. mypy installs with pip.

## Success and failure criteria

Success:
- `python3 -m pytest -m "not kernel" --block-kernel` passes.
- fast count + marked count = full collected count.
- The full suite passes with the same count as before this ADR.
- `ruff check tests` reports no findings.
- The fast suite runs in under two minutes on an idle fjord.

Failure: any of the above does not hold, or an unmarked kernel test passes or
skips under `--block-kernel`.

## After Action Report

Measured 2026-12-01 on fjord at load average 2 to 3 from other agents' jobs
(not idle).

| Criterion | Result |
|---|---|
| Fast suite passes with `--block-kernel` | Met: 510 passed, 19 kernel modules skipped at import, 42 s. |
| fast + marked = full | Met: 510 + 346 = 856 collected (846 before this ADR plus the 10 tests of `tests/test_kernel_block.py`). |
| Full suite passes with the same count | Met with one caveat: 856 collected, 855 passed, 1 failed, 12.5 minutes. The failure, `tests/test_detected_fact_merge.py::test_starter_holes_get_an_axis_and_feature_alignment_evaluates`, predates this branch (ADR 0061's exit code meets ADR 0066); master fixed it in `ca5d3a3`, which this branch includes after a rebase. |
| `ruff check tests` clean | Met. 15 findings fixed: 8 `zip()` calls made `strict=True` (each pairs equal-length vectors, so a length mismatch now fails the test instead of truncating), 5 loop names `l` renamed, one unused import, one f-string without placeholders. |
| Fast suite under two minutes | Met only with `--block-kernel` (42 s). Unblocked, the same tests took 5 min 55 s, nearly all of it build123d imports in `cadx` subprocesses (Decision 2). |

Marking: 346 tests carry `kernel`: 19 files with a module-level mark and 110
per-test marks in 34 mixed files. An unmarked run under `--block-kernel`
found them. No run artifact of the blocked fast suite contains the shim's
error text, so no kernel-free test passes by failing for the wrong reason.

Inverse check: no marked test passes under the real `--block-kernel` (8 fail,
269 skip by `importorskip`). Under the dummy-attribute shim, 25 functions
(53 cases) in 7 module-marked files passed. All were unmarked and pass in the
real blocked fast suite: `test_center_of_mass` 10, `test_sheet_metal_bend_validity`
7, `test_sheet_metal_bend` 5, `test_bom` 3, `test_multi_view_shots` 3,
`test_assembly_rendering` 1, `test_contact_sheet` 1. One dummy-mode pass,
`test_dxf_export_unit.py::test_export_flats_records_failure_as_warning`, was
false (the dummy satisfied the `ExportDXF` availability probe) and stays
marked.

Second marker: not added. The slowest kernel-free tests take 6 to 10 s
unblocked, but blocked the whole fast suite takes 42 s.

Ruff on `src/` (not fixed here): 42 findings: B905 36, B023 2
(`renderer.py:953`, a lambda called within its loop iteration, so a false
positive), F401 2, E741 1, B007 1. Mypy on `src/cadx` (not fixed here): 46
errors in 6 files: arg-type 20, index 9, attr-defined 4, union-attr 3,
return-value 3, operator 3, assignment 2, misc 1, list-item 1; by file,
evaluate 20, renderer 12, inspector 8, runner 4, sheetmetal 2, publish 1.

### Phase two: `src/` lint and types

Done after the ADR 0067 module split merged (master `d893744`), on branch
`opus/adr-0068-src-lint`. The goal was zero findings with no behavior change.

| Criterion | Result |
|---|---|
| `ruff check src tests` clean | Met: 41 findings fixed. |
| `python3 -m mypy` clean | Met: 46 errors fixed, no `type: ignore`, configuration unchanged. |
| Fast suite passes with `--block-kernel` | Met: 512 passed, 19 skipped, 258 deselected, 38 s. |
| Extended suite passes | Met: 858 passed in 11 min 33 s (load average 1 to 1.8). |

Ruff. B905 had 36 `zip()` calls. Six are `strict=True` because the two
sequences have equal length by construction in that code: `compare._same`
(lengths compared just before), `evaluate._check_feature_dimension` (the
values list is built from the selection one line above), two
`inspector` sites over `vector_from` 3-vectors, `inspector` arc flags
(`_bend_arc_flags` returns one flag per cylinder), and `renderer._bounds_union`
(both lists built with `range(3)`). Twenty-eight are `strict=False`: their
lengths come from `spatial.json`, a design, or a caller, so they keep the
truncation they had. The DFM flange walk zipped a list with its own tail and
is now `itertools.pairwise`; the specular half-vector sum of two 3-tuples is
written out per component. B023 (`renderer.py`, view SVG loop) binds the loop
variables as lambda defaults; the lambda was called within its iteration, so
this changes nothing at runtime. E741 renamed `l`; B007 iterates
`by_object.values()`; F401 removed an unused `json` import.

Mypy. Fixes by kind, all without runtime effect:
- Annotations: `apexmesh._api_error_type` returns `type[BaseException]`
  (the reported "raise of a non-exception type" was this annotation, not a
  defect); the export format tables in `exports.py`; a detected cylinder
  feature in `inspector.py` as `dict[str, Any]`; `sheetmetal`'s flat profile
  as `Any`, matching its dataclass field; `renderer._shade_triangle` and
  `_composite_translucent` colors as `tuple[int, ...]`, because their length
  follows the material spec.
- Narrowing: `isinstance(source, str)` before two dict lookups keyed by
  source label in `inspector.py`; a `density is not None` and an
  `inertia is not None` that the surrounding guard already implies; six
  `assert value is not None` after the error return of helpers that return
  exactly one of `(value, error)` in `evaluate.py`.
- One `cast` in `evaluate._check_interference`: `_interference_objects` returns
  `(None, None)` only for a `spatial.json` whose `objects` is null, which then
  fails exactly as before.
- `renderer`: projectors carried their camera view as an attribute set on a
  function. A small `_Projector` class now holds the projection and `view`;
  `_project_iso` and the orthographic cameras are instances with the same
  call signature and the same `view` values. 3-tuples are built per
  component instead of from generators, and the SVG layer colors are
  `ezdxf.colors.RGB`, the type build123d declares; it is a tuple, so
  build123d takes the same conversion branch.

No real defect was found, so no test was added.
