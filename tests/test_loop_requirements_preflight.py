"""`cadx loop` checks the requirements file before its first run (ADR 0069).

ADR 0069 made a missing or check-free requirements file a named error for
``cadx evaluate``. In the loop the same file was read only after the first run
and render, so the error arrived as a traceback with run ``0001`` left behind.
Kernel-free: the design publishes plain dict geometry.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

DESIGN = """
from cadx import publish


def build(params):
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [80, 20, 4]}}, role="final")
"""

GOOD = """
checks:
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: 80
    tolerance: 0.1
"""


def _loop(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", "loop", "design.py", "--max-iterations", "2", *args],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        (None, "not found"),
        ("", "no checks"),
        ("checks: []\n", "no checks"),
        ("check:\n  - id: a\n", "check"),
        ("- 1\n", "mapping"),
        ("checks: [\n", "YAML"),
    ],
    ids=["missing", "empty", "no-checks", "unknown-key", "not-a-mapping", "unparsable"],
)
def test_bad_requirements_file_is_a_cli_error_before_any_run(tmp_path, text, fragment):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    if text is not None:
        (tmp_path / "requirements.yaml").write_text(text, encoding="utf-8")

    result = _loop(tmp_path, "--agent-command", "true")

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr == ""  # a named input error, not a traceback
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert "requirements.yaml" in payload["message"]
    assert fragment in payload["message"]
    assert not (tmp_path / "artifacts" / "runs").exists()
    assert not (tmp_path / "artifacts" / "loop.json").exists()


def test_good_requirements_file_still_converges(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "requirements.yaml").write_text(GOOD, encoding="utf-8")

    result = _loop(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert (payload["status"], payload["iterations"]) == ("pass", 1)
