"""A mate spec with a ``None`` frame fails at one check in ``_mate_frames``.

``mate()`` rejects a missing anchor or target, but ``publish(mate=...)``
accepts a hand-built spec mapping, so a ``None`` frame can still arrive.
It is rejected once, where both mate resolution functions read the frames,
for dict geometry and real shapes alike; the outcome is the usual
``mate_failed`` warning with the part left unplaced (ADR 0024).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_BLOCK = '{"bbox": {"min": [0, 0, 0], "max": [5, 5, 5]}}'


def _run_design(tmp_path: Path, body: str):
    (tmp_path / "design.py").write_text(body, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", str(tmp_path / "design.py")],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    payload = json.loads(result.stdout)
    diagnostics = json.loads((tmp_path / payload["artifact_dir"] / "diagnostics.json").read_text(encoding="utf-8"))
    return result, diagnostics


def _assert_mate_failed(result, diagnostics, frame):
    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["label"] == "arm"
    assert warning["message"].startswith(f"mate of 'arm' {frame} is None: cannot interpret None as a mate frame")
    assert "mate(...)" in warning["message"]
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert "placement" not in arm


@pytest.mark.parametrize(
    ("spec", "frame"),
    [('"anchor": None, "target": [1, 2, 3]', "anchor"), ('"anchor": [0, 0, 0], "target": None', "target")],
    ids=["anchor", "target"],
)
def test_a_none_frame_on_a_dict_child_is_a_mate_failed_warning(tmp_path, spec, frame):
    result, diagnostics = _run_design(
        tmp_path,
        "from cadx import publish\n\n\ndef build(params):\n"
        f'    publish("base", {_BLOCK})\n'
        f'    publish("arm", {_BLOCK}, mate={{"to": "base", {spec}}})\n',
    )
    _assert_mate_failed(result, diagnostics, frame)


@pytest.mark.kernel
@pytest.mark.parametrize(
    ("spec", "frame"),
    [('"anchor": None, "target": Location((1, 2, 3))', "anchor"), ('"anchor": Location(), "target": None', "target")],
    ids=["anchor", "target"],
)
def test_a_none_frame_on_a_real_child_is_a_mate_failed_warning(tmp_path, spec, frame):
    result, diagnostics = _run_design(
        tmp_path,
        "from build123d import Box, Location\nfrom cadx import publish\n\n\ndef build(params):\n"
        '    publish("base", Box(10, 10, 10))\n'
        f'    publish("arm", Box(1, 1, 1), mate={{"to": "base", {spec}}})\n',
    )
    _assert_mate_failed(result, diagnostics, frame)
