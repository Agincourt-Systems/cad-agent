"""The ``--block-kernel`` mode of tests/conftest.py (ADR 0068).

The fast suite (``-m "not kernel"``) is only trustworthy if every test that
needs the CAD kernel carries the ``kernel`` marker. ``--block-kernel`` makes
build123d and OCP unimportable for a session, including in subprocesses, so a
missing marker shows up as a failure. These tests run an inner pytest session
in a subprocess (the mode patches ``sys.path`` and ``subprocess.Popen``, which
must not leak into this session) with a copy of the real conftest.
"""

from __future__ import annotations

import site
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

CONFTEST = Path(__file__).with_name("conftest.py")


@pytest.fixture
def inner(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    # pytester points HOME at a temp dir, which hides a --user install of
    # pytest and the kernel (fjord has no venv); pin the user base.
    monkeypatch.setenv("PYTHONUSERBASE", site.getuserbase())
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    return pytester


def _run(inner: pytest.Pytester, *args: str) -> pytest.RunResult:
    return inner.runpytest_subprocess("--block-kernel", "-p", "no:cacheprovider", *args)


@pytest.mark.parametrize("module", ["build123d", "OCP"])
def test_unmarked_inprocess_kernel_import_fails(inner: pytest.Pytester, module: str) -> None:
    inner.makepyfile(
        f"""
        def test_needs_kernel():
            import {module}
        """
    )
    _run(inner).assert_outcomes(failed=1)


def test_unmarked_importorskip_is_a_failure_not_a_skip(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        """
        import pytest

        def test_needs_kernel():
            pytest.importorskip("build123d")
        """
    )
    result = _run(inner)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*not marked 'kernel'*"])


def test_marked_importorskip_stays_a_skip(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        """
        import pytest

        @pytest.mark.kernel
        def test_needs_kernel():
            pytest.importorskip("build123d")
        """
    )
    _run(inner).assert_outcomes(skipped=1)


def test_unrelated_importorskip_stays_a_skip(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        """
        import pytest

        def test_optional():
            pytest.importorskip("cadx_no_such_module")
        """
    )
    _run(inner).assert_outcomes(skipped=1)


def test_subprocess_with_replaced_pythonpath_cannot_import_kernel(inner: pytest.Pytester) -> None:
    # Test helpers build env={**os.environ, "PYTHONPATH": "<src>"}, which would
    # drop a shim that lives only in the inherited PYTHONPATH.
    inner.makepyfile(
        """
        import os, subprocess, sys

        def test_child():
            env = {**os.environ, "PYTHONPATH": "/nonexistent"}
            done = subprocess.run(
                [sys.executable, "-c", "import build123d"],
                env=env, capture_output=True, text=True,
            )
            assert done.returncode != 0
            assert "--block-kernel" in done.stderr

        def test_child_inherited_env():
            done = subprocess.run(
                [sys.executable, "-c", "import OCP"], capture_output=True, text=True,
            )
            assert done.returncode != 0
        """
    )
    _run(inner).assert_outcomes(passed=2)


def test_marked_module_failing_import_is_skipped(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        test_marked="""
        import pytest
        import build123d

        pytestmark = pytest.mark.kernel

        def test_a():
            pass
        """,
        test_marked_skip="""
        import pytest

        pytestmark = [pytest.mark.kernel]
        pytest.importorskip("build123d")

        def test_b():
            pass
        """,
    )
    _run(inner).assert_outcomes(skipped=2)


def test_unmarked_module_failing_import_is_an_error(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        test_plain="""
        import build123d

        def test_a():
            pass
        """,
        test_plain_skip="""
        import pytest
        pytest.importorskip("build123d")

        def test_b():
            pass
        """,
    )
    result = _run(inner)
    result.assert_outcomes(errors=2)


def test_kernel_free_test_passes_and_marker_is_registered(inner: pytest.Pytester) -> None:
    inner.makepyfile(
        """
        import json, pytest

        def test_plain():
            assert json.loads("[1]") == [1]

        @pytest.mark.kernel
        def test_marked_deselected():
            import build123d
        """
    )
    _run(inner, "--strict-markers", "-m", "not kernel").assert_outcomes(passed=1, deselected=1)


def test_without_block_kernel_skips_are_not_converted(inner: pytest.Pytester) -> None:
    # Without the option an unmarked importorskip behaves as plain pytest: it
    # passes where build123d is installed and skips where it is not (or where
    # this outer session itself runs with --block-kernel). It never fails.
    inner.makepyfile(
        """
        import pytest

        def test_optional_kernel():
            pytest.importorskip("build123d")
        """
    )
    outcomes = inner.runpytest_subprocess("-p", "no:cacheprovider").parseoutcomes()
    assert outcomes.get("failed", 0) == 0
    assert outcomes.get("passed", 0) + outcomes.get("skipped", 0) == 1
