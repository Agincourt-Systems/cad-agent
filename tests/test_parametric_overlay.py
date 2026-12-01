"""ADR 0058: parametric sets overlay the parameters the run executed with.

A set names only the parameters it varies; every other parameter keeps the
run's value. The kernel test reproduces the review's case (a plate run at
``tilt: 30`` swept with ``{unrelated: 1}`` must stay tilted). The kernel-free
tests use a dictionary publication whose bbox depends on ``params`` so the
real ``cadx run`` / ``evaluate`` / ``sweep`` path runs in about a second.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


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
        timeout=600,
    )


def ok_json(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


SYNTHETIC_DESIGN = """
from cadx import publish


def build(params):
    width = float(params.get("width", 10))
    height = float(params.get("height", 4))
    publish(
        "plate",
        {
            "bbox": {"min": [0, 0, 0], "max": [width, 20, height]},
            "topology": {"solids": 1, "faces": 6, "edges": 12, "vertices": 8},
        },
        role="final",
    )
"""

SWEEP = """
checks:
  - id: stack_up
    type: parametric
    params:
      - {unrelated: 1}
      - {width: 50}
    checks:
      - {id: w, type: dimension, target: obj.plate.bbox.size.x, min: 0}
      - {id: h, type: dimension, target: obj.plate.bbox.size.z, min: 0}
"""


def _synthetic_run(tmp_path: Path) -> Path:
    (tmp_path / "design.py").write_text(SYNTHETIC_DESIGN, encoding="utf-8")
    (tmp_path / "params.yaml").write_text("width: 40\nheight: 7\n", encoding="utf-8")
    payload = ok_json(run_cadx(tmp_path, "run", "design.py", "--params", "params.yaml"))
    assert payload["status"] == "ok", payload
    (tmp_path / "requirements.yaml").write_text(SWEEP, encoding="utf-8")
    return tmp_path / payload["artifact_dir"]


def _observed(sweep: dict) -> list[dict[str, float]]:
    return [{c["id"]: c["observed"] for c in s["checks"]} for s in sweep["sets"]]


def test_evaluate_overlays_sets_on_run_params(tmp_path):
    """Unnamed parameters keep the run's values; named ones override them."""

    run_dir = _synthetic_run(tmp_path)
    ok_json(run_cadx(tmp_path, "evaluate", str(run_dir), "--requirements", "requirements.yaml"))
    sweep = json.loads((run_dir / "checks.json").read_text())["checks"][0]

    assert sweep["status"] == "pass", sweep
    # Set 1 names neither width nor height: both stay at the run's 40 and 7,
    # not the design defaults 10 and 4.
    assert _observed(sweep) == [{"w": 40, "h": 7}, {"w": 50, "h": 7}]
    assert sweep["base_params"] == {"width": 40, "height": 7}
    # The set record keeps the set exactly as written.
    assert [s["params"] for s in sweep["sets"]] == [{"unrelated": 1}, {"width": 50}]
    assert "warning" not in sweep


def test_sweep_command_overlays_sets_on_run_params(tmp_path):
    """`cadx sweep` takes the same overlay path as `cadx evaluate`."""

    run_dir = _synthetic_run(tmp_path)
    payload = ok_json(run_cadx(tmp_path, "sweep", str(run_dir), "--requirements", "requirements.yaml"))
    assert _observed(payload["sweeps"][0]) == [{"w": 40, "h": 7}, {"w": 50, "h": 7}]


@pytest.mark.parametrize("record", [None, "- not\n- a mapping\n"])
def test_run_without_param_record_uses_sets_alone(tmp_path, record):
    """A run directory without a usable params.resolved.yaml does not abort.

    The sets run with their own parameters only (the pre-ADR behavior), and the
    record says why through ``base_params: null`` and a ``warning``.
    """

    run_dir = _synthetic_run(tmp_path)
    params_file = run_dir / "params.resolved.yaml"
    if record is None:
        params_file.unlink()
    else:
        params_file.write_text(record, encoding="utf-8")

    ok_json(run_cadx(tmp_path, "evaluate", str(run_dir), "--requirements", "requirements.yaml"))
    sweep = json.loads((run_dir / "checks.json").read_text())["checks"][0]
    assert sweep["base_params"] is None
    assert "params.resolved.yaml" in sweep["warning"]
    assert _observed(sweep) == [{"w": 10, "h": 4}, {"w": 50, "h": 4}]
    assert sweep["status"] == "pass"


@pytest.mark.kernel
def test_tilted_plate_keeps_run_tilt_in_sweep(tmp_path):
    """Kernel reproduction of the review case: tilt 30 survives an unrelated set.

    An 80 x 20 x 4 plate rotated 30 degrees about X has a bbox z of
    20 sin 30 + 4 cos 30 = 13.46; at the default tilt 0 it is 4.0.
    """

    pytest.importorskip("build123d")
    (tmp_path / "design.py").write_text(
        """
from build123d import Box, Rot

from cadx import publish


def build(params):
    publish("plate", Rot(float(params.get("tilt", 0)), 0, 0) * Box(80, 20, 4), role="final")
""",
        encoding="utf-8",
    )
    (tmp_path / "params.yaml").write_text("tilt: 30\n", encoding="utf-8")
    payload = ok_json(run_cadx(tmp_path, "run", "design.py", "--params", "params.yaml"))
    assert payload["status"] == "ok", payload
    run_dir = tmp_path / payload["artifact_dir"]
    (tmp_path / "requirements.yaml").write_text(
        """
checks:
  - id: tilt_kept
    type: parametric
    params: [{unrelated: 1}]
    checks:
      - {id: z, type: dimension, target: obj.plate.bbox.size.z, equals: 13.46, tolerance: 0.01}
""",
        encoding="utf-8",
    )
    ok_json(run_cadx(tmp_path, "evaluate", str(run_dir), "--requirements", "requirements.yaml"))
    sweep = json.loads((run_dir / "checks.json").read_text())["checks"][0]
    assert sweep["status"] == "pass", sweep
    assert sweep["sets"][0]["checks"][0]["observed"] == pytest.approx(13.46, abs=0.01)
