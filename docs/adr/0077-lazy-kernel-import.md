# ADR 0077 — A run of plain dict geometry does not import the CAD kernel

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-12-01 (second entry), "Observation" and proposal B1

## Motivation

A `cadx run` of a design that publishes only plain dict geometry (a bounding
box, no real shape) has no use for build123d or OCP, yet the run imports
build123d, which costs about 2 s per process on fjord. Most fast-suite tests
are such runs through a `cadx` subprocess, so the fast suite takes about 45 s
only with `--block-kernel` (ADR 0068) and about 6 minutes without it. An agent
iterating on a synthetic design pays the same 2 s on every run.

Tracing every import attempt in the CLI process and the worker found two
sources, both in the worker:

- `runner.runtime_metadata()` imports build123d to read `__version__` for
  `diagnostics.json` `runtime.build123d_version`.
- `inspector._auto_detect_features` imports `build123d.import_step` before it
  looks for STEP exports, of which a dict-only run has none.

The other guarded imports in the run path (`exports`, `mass`, `placement`)
are reached only for real shapes or real `Location` placements.

## Decision

1. **Scope.** A run whose publications are all plain dicts does not import
   `build123d` or `OCP` in the CLI process or in the worker. A run that
   publishes a real shape behaves as before. A design that imports build123d
   itself still does (the design's choice; the `cadx init` starter does).
2. **Version without the import.** `runtime_metadata()` takes
   `build123d.__version__` from `sys.modules` when the design already imported
   build123d (every run with a real shape), so that value is unchanged by
   construction. Otherwise it reads `importlib.metadata.version("build123d")`,
   and records None when the distribution is not installed, as before. On
   fjord the two agree: `build123d.__version__` and the metadata are both
   `0.10.0` (build123d's `version.py` reads the setuptools-scm `_version.py`
   written at install time). No OCP or OCCT version is recorded today, so none
   is added.
3. **Feature detection** returns `[], []` before importing build123d when the
   run has no STEP export. With no export, the old code's loop did nothing
   after the import, so the result is the same.
4. **Observation for the tests.** A `usercustomize` shim first on
   `PYTHONPATH` runs at startup in the CLI process and in the worker (which
   inherits the environment) and logs every *attempt* to import `build123d`
   or `OCP` from a `sys.meta_path` finder ahead of the real finders, plus each
   process start, so the test can prove the shim ran in both processes.
   `usercustomize` rather than `sitecustomize`, because Debian ships a
   `sitecustomize` that a shim would shadow.
5. **Marking.** The no-import test is not marked `kernel`. It logs attempts,
   not successful imports, so it detects a regression with or without
   `--block-kernel` (a blocked attempt still reaches the logger), and it runs
   in the fast suite, where a regression shows first. It is skipped only when
   no `build123d` is findable. The real-shape mirror test needs the kernel
   and is marked `kernel` (extended suite). `--block-kernel` and the marker
   rules are unchanged (ADR 0068).

## Options considered

- **Keep importing, but in a background thread.** Rejected: it hides the
  cost only when the run is longer than the import, and a dict run is not.
- **Read the version by executing build123d's `_version.py` directly.**
  Rejected: it depends on a private file layout; the distribution metadata is
  the public source and agrees on a regular install.
- **Observe with `python -X importtime` / `PYTHONPROFILEIMPORTTIME`.**
  Rejected: the worker's stderr is captured into `diagnostics.json`
  `captured_stderr`, so the trace would pollute the artifact under test, and
  it records only successful imports, so it is blind under `--block-kernel`.
- **Mark the no-import test `kernel`.** Rejected: it does not need the kernel
  to run, and the extended suite alone would catch a regression late.

## Success and failure criteria

- Success: the no-import test fails before the change and passes after,
  blocked and unblocked; the real-shape test passes, with `runtime` equal to
  `{"python_version", "build123d_version": build123d.__version__}`.
- Success: the kernel test files of the run path pass unchanged.
- Success: the unblocked fast suite is much closer to the blocked one, and
  `cadx run` of a dict design drops by about the import time.
- Failure: any `diagnostics.json` value changes for a run on a regular
  install, or a run with a real shape changes behavior.

### Known difference

Under `--block-kernel`, build123d is installed but unimportable. The old code
recorded `build123d_version: null` for a dict run there; the new code records
the installed version. No test asserted the old value, and outside the block
an installed but unimportable build123d is a broken install. On an editable
(development) install of build123d, `__version__` comes from setuptools-scm at
import time and can differ from the metadata; a dict run would then record
the metadata version.

## After Action Report

- **No kernel import for a dict run.** `test_a_plain_dict_run_never_tries_to_import_the_kernel`
  failed before the change (123 logged attempts unblocked, starting with
  `runtime_metadata`; one blocked attempt under `--block-kernel`) and passes
  after, blocked and unblocked; the shim logged both the CLI and the worker
  process. Met.
- **Real shape unchanged.** `test_a_real_shape_run_still_imports_the_kernel_and_records_its_version`
  (marked `kernel`): the worker imports build123d, `runtime` equals
  `{"python_version": ..., "build123d_version": build123d.__version__}`, and
  STEP and STL exports are written. The whole `kernel` set passes: 458 tests,
  6 min 40 s. Met.
- **Version value.** On fjord `build123d.__version__` and
  `importlib.metadata.version("build123d")` are both `0.10.0`;
  `test_the_runtime_version_matches_the_installed_distribution` pins it. Two
  in-process tests pin the other branches (module already imported; not
  installed). They passed before the change too, since they pin unchanged
  behavior.
- **Timings on fjord** (master `555d813` against this branch; other agents
  were loading the host, so differences of a few seconds are noise):

  | Measure | Before | After |
  |---|---|---|
  | `pytest -m "not kernel"` (unblocked) | 8 min 24 s | 66 s |
  | `pytest -m "not kernel" --block-kernel` | 52 s | 51-60 s |
  | `cadx run` of a dict design (wall, 3 runs) | 2.48-2.56 s | 0.22-0.26 s |

  The unblocked fast suite is now within about 10% of the blocked one, so no
  further kernel importer was chased.
