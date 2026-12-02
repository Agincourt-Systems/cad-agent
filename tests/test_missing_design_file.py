"""A missing or wrong-kind design path is a named CLI error (ADR 0061 convention).

Kernel-free: the CLI fails before any design executes. Exercised through a
subprocess, the way an agent calls ``cadx``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.runner import DesignFileError, run_design


def run_cadx(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _assert_design_error(tmp_path: Path, result: subprocess.CompletedProcess[str], name: str) -> None:
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["message"].startswith("design file not found: ")
    assert name in payload["message"]
    assert not (tmp_path / "artifacts" / "runs").exists()


@pytest.mark.parametrize("command", ["run", "loop"])
def test_missing_design_is_a_named_error_with_no_run_directory(tmp_path, command):
    result = run_cadx(tmp_path, command, "missing.py")

    _assert_design_error(tmp_path, result, "missing.py")


@pytest.mark.parametrize("command", ["run", "loop"])
def test_a_directory_as_design_is_a_named_error(tmp_path, command):
    (tmp_path / "designs").mkdir()

    result = run_cadx(tmp_path, command, "designs")

    _assert_design_error(tmp_path, result, "designs")


def test_run_design_raises_before_allocating_a_run_directory(tmp_path):
    with pytest.raises(DesignFileError, match="gone.py"):
        run_design(tmp_path / "gone.py", tmp_path / "params.yaml", tmp_path / "artifacts")

    assert not (tmp_path / "artifacts").exists()
