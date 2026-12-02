"""ADR 0069: the requirements file itself is validated before any check runs.

A missing, unparsable, empty, or non-mapping file, an unknown top-level key,
and a file that defines no checks are named errors, never a ``pass``.
Kernel-free: run directories are synthetic, and the one design run publishes
plain dict geometry.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.cli import main
from cadx.evaluate import evaluate_run, sweep_run
from cadx.files import RequirementsFileError, load_requirements
from cadx.loop import loop_until_done


GOOD_CHECK = """\
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: 10
"""

PARAMETRIC_CHECK = """\
  - id: sweep
    type: parametric
    params: [{width: 10}]
    checks:
      - id: w
        type: dimension
        target: obj.plate.bbox.size.x
        equals: 10
"""

DESIGN = """
from cadx import publish


def build(params):
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [params.get("width", 10), 20, 4]}}, role="final")
"""


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    plate = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [10, 20, 4], "size": [10, 20, 4]}}
    (run_dir / "spatial.json").write_text(json.dumps({"objects": [plate], "features": []}), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    return run_dir


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "requirements.yaml"
    path.write_text(text, encoding="utf-8")
    return path


# (file text, substrings the error message must contain)
_BAD_FILES = [
    pytest.param("", ["is empty", "defines no checks"], id="empty-file"),
    pytest.param("# only a comment\n", ["is empty"], id="comment-only"),
    pytest.param("units: mm\n", ["defines no checks"], id="no-checks-key"),
    pytest.param("units: mm\nchecks:\n", ["defines no checks"], id="checks-null"),
    pytest.param("checks: []\n", ["defines no checks"], id="checks-empty-list"),
    pytest.param(
        "check:\n" + GOOD_CHECK,
        ["unknown key 'check'", "did you mean 'checks'", "allowed keys for a requirements file: assumptions, checks, description, intent, note, units", "defines no checks"],
        id="checks-typo",
    ),
    pytest.param(
        "checks:\n" + GOOD_CHECK + "tolerances: 1\n",
        ["unknown key 'tolerances'", "allowed keys for a requirements file"],
        id="unknown-key-with-valid-checks",
    ),
    pytest.param("- id: width\n  type: dimension\n", ["must contain a YAML mapping", "list"], id="list-document"),
    pytest.param("just text\n", ["must contain a YAML mapping", "str"], id="scalar-document"),
    pytest.param("checks: [\n", ["is not valid YAML"], id="unparsable"),
    pytest.param("checks:\n  id: width\n  type: dimension\n", ["'checks' must be a list"], id="checks-mapping"),
    pytest.param("units: in\nchecks:\n" + GOOD_CHECK, ["'units' must be one of 'mm'"], id="units-inch"),
    pytest.param(
        "units: in\ncheck: []\n",
        ["'units' must be one of 'mm'", "unknown key 'check'", "defines no checks"],
        id="all-problems-at-once",
    ),
]


@pytest.mark.parametrize(("text", "expected"), _BAD_FILES)
def test_evaluate_rejects_a_bad_requirements_file(tmp_path, text, expected):
    run_dir = _run_dir(tmp_path)
    path = _write(tmp_path, text)

    with pytest.raises(RequirementsFileError) as raised:
        evaluate_run(run_dir, path)

    message = str(raised.value)
    assert str(path) in message
    for fragment in expected:
        assert fragment in message, message
    # Validation precedes every write (decision 6).
    assert not (run_dir / "checks.json").exists()
    assert not (run_dir / "report.md").exists()


@pytest.mark.parametrize(("text", "expected"), _BAD_FILES)
def test_sweep_rejects_a_bad_requirements_file(tmp_path, text, expected):
    run_dir = _run_dir(tmp_path)
    path = _write(tmp_path, text)

    with pytest.raises(RequirementsFileError) as raised:
        sweep_run(run_dir, path)

    for fragment in expected:
        assert fragment in str(raised.value)
    assert not (run_dir / "sweeps").exists()


def test_missing_requirements_file_is_a_named_value_error(tmp_path):
    path = tmp_path / "typo.yaml"

    with pytest.raises(RequirementsFileError, match="requirements file not found: .*typo.yaml"):
        evaluate_run(_run_dir(tmp_path), path)
    with pytest.raises(ValueError, match="typo.yaml"):  # in-process callers catch ValueError
        sweep_run(_run_dir(tmp_path / "second"), path)


@pytest.mark.parametrize("content", [None, b"checks: [\xff]\n"], ids=["directory", "not-utf8"])
def test_unreadable_requirements_file_is_named(tmp_path, content):
    path = tmp_path / "requirements.yaml"
    if content is None:
        path.mkdir()
    else:
        path.write_bytes(content)

    with pytest.raises(RequirementsFileError, match="could not be read"):
        load_requirements(path)


def test_loader_returns_the_mapping(tmp_path):
    path = _write(tmp_path, "units: mm\nchecks:\n" + GOOD_CHECK)

    assert load_requirements(path)["checks"][0]["id"] == "width"


def test_documented_top_level_keys_are_accepted_and_change_nothing(tmp_path):
    """``intent``, ``assumptions``, and the annotations are not interpreted."""

    annotated = (
        "units: mm\n"
        "intent: a plate 10 mm wide\n"
        "assumptions:\n  - metric\n"
        "description: free text\n"
        "note: also free text\n"
        "checks:\n" + GOOD_CHECK
    )
    first = _run_dir(tmp_path / "a")
    second = _run_dir(tmp_path / "b")

    plain = evaluate_run(first, _write(tmp_path / "a", "checks:\n" + GOOD_CHECK))
    rich = evaluate_run(second, _write(tmp_path / "b", annotated))

    assert plain["status"] == rich["status"] == "pass"
    assert (plain["passed"], plain["total"]) == (rich["passed"], rich["total"]) == (1, 1)


def test_sweep_with_no_parametric_check_is_an_error(tmp_path):
    path = _write(tmp_path, "checks:\n" + GOOD_CHECK)

    with pytest.raises(RequirementsFileError, match="defines no parametric checks"):
        sweep_run(_run_dir(tmp_path), path)


# --- CLI: exit 1, JSON error, no traceback (ADR 0061 convention) ---------------


@pytest.mark.parametrize("command", ["evaluate", "sweep"])
def test_cli_missing_default_requirements_file(tmp_path, monkeypatch, capsys, command):
    monkeypatch.chdir(tmp_path)
    run_dir = _run_dir(tmp_path)

    code = main([command, str(run_dir)])

    captured = capsys.readouterr()
    assert code == 1
    payload = json.loads(captured.out)
    assert payload["status"] == "error"
    assert payload["message"] == "requirements file not found: requirements.yaml"
    assert captured.err == ""


@pytest.mark.parametrize(
    ("command", "text", "fragment"),
    [
        ("evaluate", "checks: []\n", "defines no checks"),
        ("sweep", "", "is empty"),
        ("sweep", "checks:\n" + GOOD_CHECK, "defines no parametric checks"),
        ("evaluate", "chekcs:\n" + GOOD_CHECK, "unknown key 'chekcs'"),
    ],
)
def test_cli_bad_requirements_file_is_a_json_error(tmp_path, capsys, command, text, fragment):
    run_dir = _run_dir(tmp_path)
    path = _write(tmp_path, text)

    code = main([command, str(run_dir), "--requirements", str(path)])

    captured = capsys.readouterr()
    assert code == 1
    payload = json.loads(captured.out)
    assert payload["status"] == "error"
    assert fragment in payload["message"] and str(path) in payload["message"]
    assert captured.err == ""


def test_cli_evaluate_with_a_valid_file_still_passes(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)

    code = main(["evaluate", str(run_dir), "--requirements", str(_write(tmp_path, "units: mm\nchecks:\n" + GOOD_CHECK))])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"


def test_cli_sweep_with_a_parametric_check_still_runs(tmp_path):
    """A valid sweep file is unchanged; run as a subprocess like an agent would."""

    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}

    def cadx(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "cadx.cli", *args], cwd=tmp_path, env=env, text=True, capture_output=True, check=False
        )

    run_dir = json.loads(cadx("run", "design.py").stdout)["artifact_dir"]
    _write(tmp_path, "checks:\n" + GOOD_CHECK.replace("equals: 10", "min: 1") + PARAMETRIC_CHECK)

    result = cadx("sweep", run_dir)

    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "pass" and [sweep["id"] for sweep in payload["sweeps"]] == ["sweep"]


# --- cadx loop (decision 8): measured, loop.py unchanged -----------------------


def test_loop_with_an_empty_requirements_file_does_not_pass(tmp_path, monkeypatch):
    """Before ADR 0069 the loop stopped with ``pass`` on zero checks."""

    monkeypatch.chdir(tmp_path)
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    _write(tmp_path, "")

    with pytest.raises(RequirementsFileError, match="is empty"):
        loop_until_done(
            tmp_path / "design.py",
            tmp_path / "params.yaml",
            tmp_path / "requirements.yaml",
            tmp_path / "runs",
            tmp_path / "loop.json",
            None,
            1,
            30,
        )
