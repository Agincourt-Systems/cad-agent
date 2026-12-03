"""ADR 0089: a requirements file needs unique check ids, each a string or an integer.

``cadx evaluate`` accepted a file in which two checks shared an id (or had an
id of ``null``, ``true``, a float, or a list) and wrote a ``checks.json``
that ``cadx compare`` then rejected. ``requirements.load_checks`` now rejects
the file, so ``evaluate``, ``sweep``, and ``loop`` report it before anything
runs. Kernel-free: the designs publish plain dict geometry.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.cli import main
from cadx.compare import compare_runs
from cadx.files import RequirementsFileError
from cadx.requirements import load_checks

SPATIAL = {
    "objects": [{"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [80, 20, 4], "size": [80, 20, 4]}}],
    "features": [],
}


def _dimension(check_id, axis=0, equals=80):
    return {"id": check_id, "type": "dimension", "target": f"obj.plate.bbox.size.{'xyz'[axis]}", "equals": equals}


def _requirements(tmp_path: Path, checks: list) -> Path:
    path = tmp_path / "requirements.yaml"
    path.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    return path


def _run_dir(tmp_path: Path, name: str = "run") -> Path:
    run_dir = tmp_path / name
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(SPATIAL), encoding="utf-8")
    return run_dir


def _error(tmp_path: Path, checks: list) -> str:
    path = _requirements(tmp_path, checks)
    with pytest.raises(RequirementsFileError) as info:
        load_checks(path)
    message = str(info.value)
    assert message.startswith(f"requirements file {path}: ")
    return message


# ---------------------------------------------------------------- load_checks


def test_a_repeated_id_names_the_id_and_both_positions(tmp_path):
    message = _error(tmp_path, [_dimension("width"), _dimension("height", 1, 20), _dimension("width", 1, 20)])

    assert message.endswith("checks[2] repeats the id 'width' of checks[0]")


def test_every_repeat_is_named_against_the_first_use(tmp_path):
    message = _error(tmp_path, [_dimension("a"), _dimension("a"), _dimension("b"), _dimension("a"), _dimension("b")])

    assert "checks[1] repeats the id 'a' of checks[0]" in message
    assert "checks[3] repeats the id 'a' of checks[0]" in message
    assert "checks[4] repeats the id 'b' of checks[2]" in message


def test_an_integer_id_and_its_decimal_string_are_one_id(tmp_path):
    message = _error(tmp_path, [_dimension(7), _dimension("7")])

    assert message.endswith("checks[1] repeats the id '7' of checks[0]")


@pytest.mark.parametrize(
    "check_id", [None, True, False, 7.5, ["width"], {"name": "width"}], ids=["null", "true", "false", "float", "list", "mapping"]
)
def test_an_id_that_is_not_a_string_or_an_integer_is_named_by_position(tmp_path, check_id):
    message = _error(tmp_path, [_dimension("width"), _dimension(check_id)])

    assert message.endswith(f"checks[1] has an id that is not a string or an integer: {check_id!r}")


def test_a_bad_type_and_a_repeat_are_both_reported(tmp_path):
    message = _error(tmp_path, [_dimension("a"), _dimension(None), _dimension("a")])

    assert "checks[1] has an id that is not a string or an integer: None" in message
    assert "checks[2] repeats the id 'a' of checks[0]" in message


def test_unique_string_and_integer_ids_load_as_written(tmp_path):
    checks = [_dimension("width"), _dimension(7), _dimension("8"), _dimension(-7), _dimension("")]

    assert load_checks(_requirements(tmp_path, checks)) == checks


@pytest.mark.parametrize("entry", [None, "width", ["width"], {"type": "dimension"}], ids=["null", "string", "list", "no-id"])
def test_entries_without_an_id_are_left_to_fail_alone(tmp_path, entry):
    checks = [_dimension("width"), entry, entry]

    assert load_checks(_requirements(tmp_path, checks)) == checks


def test_sub_check_ids_of_a_parametric_check_are_not_judged(tmp_path):
    sweep = {"id": "sweep", "type": "parametric", "params": [{"w": 1}], "checks": [_dimension("width"), _dimension("width")]}
    checks = [_dimension("width"), sweep]

    assert load_checks(_requirements(tmp_path, checks)) == checks


# ------------------------------------------------------------------------ CLI


def test_evaluate_reports_a_repeated_id_and_writes_no_checks(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    (run_dir / "checks.json").write_text('{"checks": []}', encoding="utf-8")
    requirements = _requirements(tmp_path, [_dimension("width"), _dimension("width", 1, 20)])

    code = main(["evaluate", str(run_dir), "--requirements", str(requirements)])

    captured = capsys.readouterr()
    assert code == 1 and captured.err == ""
    assert json.loads(captured.out) == {
        "status": "error",
        "message": f"requirements file {requirements}: checks[1] repeats the id 'width' of checks[0]",
    }
    assert not (run_dir / "checks.json").exists()


def test_sweep_reports_a_repeated_id_before_running_a_set(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    sweep = {"id": "sweep", "type": "parametric", "params": [{"w": 1}], "checks": [_dimension("width")]}
    requirements = _requirements(tmp_path, [sweep, dict(sweep)])

    code = main(["sweep", str(run_dir), "--requirements", str(requirements)])

    captured = capsys.readouterr()
    assert code == 1 and captured.err == ""
    assert "checks[1] repeats the id 'sweep' of checks[0]" in json.loads(captured.out)["message"]
    assert not (run_dir / "sweeps").exists()


def test_loop_reports_a_repeated_id_before_its_first_run(tmp_path):
    (tmp_path / "design.py").write_text(
        'from cadx import publish\n\n\ndef build(params):\n'
        '    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [80, 20, 4]}}, role="final")\n',
        encoding="utf-8",
    )
    _requirements(tmp_path, [_dimension("width"), _dimension("width")])
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}

    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "loop", "design.py", "--max-iterations", "2"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )

    assert result.returncode == 1 and result.stderr == ""
    assert "checks[1] repeats the id 'width' of checks[0]" in json.loads(result.stdout)["message"]
    assert not (tmp_path / "artifacts").exists()


def test_a_file_that_evaluate_accepts_gives_checks_that_compare_accepts(tmp_path, capsys):
    requirements = _requirements(tmp_path, [_dimension(7), _dimension("width"), _dimension(8, 1, 21)])
    runs = [_run_dir(tmp_path, name) for name in ("left", "right")]

    for run_dir in runs:
        assert main(["evaluate", str(run_dir), "--requirements", str(requirements)]) == 1
    capsys.readouterr()

    assert compare_runs(*runs)["changes"]["checks"] == {"changed": {}, "added": [], "removed": []}
    statuses = {check["id"]: check["status"] for check in json.loads((runs[0] / "checks.json").read_text())["checks"]}
    assert statuses == {7: "pass", "width": "pass", 8: "fail"}
