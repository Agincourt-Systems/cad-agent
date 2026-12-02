"""A run of plain dict geometry never tries to import the CAD kernel (ADR 0077).

The observation is a ``usercustomize`` shim placed first on ``PYTHONPATH``.
Python imports it at startup in the ``cadx`` CLI process and in the
``cadx.worker`` subprocess (which inherits the environment). It logs each
process start and every *attempt* to import ``build123d`` or ``OCP``, from a
``sys.meta_path`` finder that sees the attempt before any real finder.

Logging attempts rather than successful imports makes the no-import test
meaningful with or without ``--block-kernel``: under the block, an attempt
fails with ImportError but is still logged. So that test is not marked
``kernel`` and runs in the fast suite; the mirror test builds a real shape and
is marked ``kernel``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


SHIM = '''
import os, sys

_LOG = os.environ.get("CADX_TEST_IMPORT_LOG")
_KERNEL = ("build123d", "OCP")


def _write(line):
    with open(_LOG, "a", encoding="utf-8") as handle:
        handle.write(line + "\\n")


class _Recorder:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in _KERNEL:
            _write(f"import {os.getpid()} {name}")
        return None


if _LOG:
    _write(f"start {os.getpid()} {' '.join(getattr(sys, 'orig_argv', []))}")
    sys.meta_path.insert(0, _Recorder())
'''

PLAIN_DESIGN = """
from cadx import publish


def build(params):
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [80, 20, 4]}}, role="final")
"""

SHAPE_DESIGN = """
from build123d import Box
from cadx import publish


def build(params):
    publish("box", Box(10, 20, 4), role="final")
"""


def _run_observed(tmp_path: Path, design: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    (shim_dir / "usercustomize.py").write_text(SHIM, encoding="utf-8")
    (tmp_path / "design.py").write_text(design, encoding="utf-8")
    log = tmp_path / "imports.log"
    repo_src = Path(__file__).resolve().parents[1] / "src"
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(shim_dir), str(repo_src)]),
        "CADX_TEST_IMPORT_LOG": str(log),
    }
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", "design.py"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return result, lines


def _diagnostics(tmp_path: Path, result: subprocess.CompletedProcess[str]) -> dict:
    payload = json.loads(result.stdout)
    return json.loads((tmp_path / payload["artifact_dir"] / "diagnostics.json").read_text())


@pytest.mark.skipif(
    importlib.util.find_spec("build123d") is None, reason="build123d is not installed"
)
def test_a_plain_dict_run_never_tries_to_import_the_kernel(tmp_path):
    result, lines = _run_observed(tmp_path, PLAIN_DESIGN)

    assert result.returncode == 0, result.stdout + result.stderr
    starts = [line for line in lines if line.startswith("start ")]
    # The shim ran in the CLI process and in the worker, so silence is real.
    assert len(starts) >= 2, lines
    assert any("cadx.worker" in line for line in starts), starts
    assert [line for line in lines if line.startswith("import ")] == []
    runtime = _diagnostics(tmp_path, result)["runtime"]
    assert set(runtime) == {"python_version", "build123d_version"}
    assert runtime["python_version"] == sys.version.split()[0]


def test_the_runtime_version_matches_the_installed_distribution(tmp_path):
    # Without the kernel import the version comes from the distribution's
    # metadata; it must equal what the import-based code recorded (ADR 0077).
    import importlib.metadata

    try:
        expected = importlib.metadata.version("build123d")
    except importlib.metadata.PackageNotFoundError:
        expected = None
    result, _ = _run_observed(tmp_path, PLAIN_DESIGN)

    assert _diagnostics(tmp_path, result)["runtime"]["build123d_version"] == expected


@pytest.mark.kernel
def test_a_real_shape_run_still_imports_the_kernel_and_records_its_version(tmp_path):
    build123d = pytest.importorskip("build123d")

    result, lines = _run_observed(tmp_path, SHAPE_DESIGN)

    assert result.returncode == 0, result.stdout + result.stderr
    assert any(line.startswith("import ") and line.endswith(" build123d") for line in lines)
    diagnostics = _diagnostics(tmp_path, result)
    assert diagnostics["status"] == "ok"
    assert diagnostics["runtime"] == {
        "python_version": sys.version.split()[0],
        "build123d_version": build123d.__version__,
    }
    assert {e["format"] for e in diagnostics["exports"]} >= {"step", "stl"}


# --- runtime_metadata branches, in process ------------------------------------


def test_runtime_version_is_none_when_build123d_is_not_installed(monkeypatch):
    import importlib.metadata

    from cadx.runner import runtime_metadata

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.delitem(sys.modules, "build123d", raising=False)
    monkeypatch.setattr(importlib.metadata, "version", missing)

    assert runtime_metadata()["build123d_version"] is None


def test_runtime_version_prefers_the_imported_module(monkeypatch):
    # A design that imported build123d gets exactly its __version__, as before.
    import types

    from cadx.runner import runtime_metadata

    fake = types.ModuleType("build123d")
    fake.__version__ = "9.9.9-imported"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "build123d", fake)

    assert runtime_metadata()["build123d_version"] == "9.9.9-imported"
