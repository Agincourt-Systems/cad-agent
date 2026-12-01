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
2. **Suites.** The fast suite is `python3 -m pytest -m "not kernel"`. The
   extended suite is the full `python3 -m pytest`. README "Development" lists
   both with test counts and measured times.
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
4. **Inverse check.** Run the marked tests with the kernel blocked; a marked
   test that passes does not need the kernel and is unmarked.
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
8. **Mypy.** Checks `src/cadx`. The untyped third-party packages (build123d,
   OCP, ezdxf, PIL) are listed by name in per-module overrides with
   `ignore_missing_imports`, not a global ignore, so a new untyped import is
   an error until someone decides about it. Errors are counted, not fixed, in
   this phase.

## Options considered

- **Marker name.** `kernel` (chosen) names the dependency, which is what
  decides speed. `slow` names a symptom and invites marking by feel.
- **Proof by uninstalling build123d.** Needs a second environment; fjord has no
  venv. The shim does the same per session with no install.
- **Shim via `PYTHONPATH` only.** Fails: 40 test helpers build their own
  subprocess `env` with `PYTHONPATH` set to `src/` only. Editing each helper to
  preserve the inherited path would touch 40 files for a test-mode concern;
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
