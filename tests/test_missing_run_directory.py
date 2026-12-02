"""A missing run directory, or a missing run artifact, is a named CLI error.

Every subcommand that takes a run directory reports a path that does not
exist, or is not a directory, as ``{"status": "error", "message": "run
directory not found: PATH"}`` with exit 1, no traceback, and nothing created
on disk. A directory that lacks the artifact the command reads is reported
the same way, naming the file. Kernel-free and in-process through
``cadx.cli.main``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.cli import main


def _tree(root: Path) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*"))


def _cli(capsys, *args: str) -> tuple[int, dict, str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.err


# Each command line names the run directory as RUN (and compare's other side
# as OTHER, an existing run directory with spatial.json).
_COMMANDS = [
    pytest.param(["inspect", "RUN"], id="inspect"),
    pytest.param(["render", "RUN"], id="render"),
    pytest.param(["shots", "RUN"], id="shots"),
    pytest.param(["shots", "RUN", "--out", "shots-out"], id="shots-out"),
    pytest.param(["evaluate", "RUN"], id="evaluate"),
    pytest.param(["sweep", "RUN"], id="sweep"),
    pytest.param(["bom", "RUN"], id="bom"),
    pytest.param(["compare", "RUN", "OTHER"], id="compare-left"),
    pytest.param(["compare", "OTHER", "RUN"], id="compare-right"),
    pytest.param(["publish", "RUN", "--project", "demo"], id="publish"),
]


def _other_run(tmp_path: Path) -> Path:
    other = tmp_path / "other"
    other.mkdir()
    (other / "spatial.json").write_text(json.dumps({"objects": [], "features": []}), encoding="utf-8")
    return other


def _argv(template: list[str], run_dir: Path, other: Path) -> list[str]:
    return [str(run_dir) if arg == "RUN" else str(other) if arg == "OTHER" else arg for arg in template]


@pytest.mark.parametrize("template", _COMMANDS)
def test_missing_run_directory_is_a_named_error(tmp_path, monkeypatch, capsys, template):
    monkeypatch.chdir(tmp_path)
    other = _other_run(tmp_path)
    missing = tmp_path / "runs" / "0042"
    before = _tree(tmp_path)

    code, payload, err = _cli(capsys, *_argv(template, missing, other))

    assert code == 1
    assert payload == {"status": "error", "message": f"run directory not found: {missing}"}
    assert err == ""
    # Nothing is created: no run directory, no views/, no --out directory.
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("template", _COMMANDS)
def test_a_file_as_run_directory_is_a_named_error(tmp_path, monkeypatch, capsys, template):
    monkeypatch.chdir(tmp_path)
    other = _other_run(tmp_path)
    not_a_dir = tmp_path / "run.json"
    not_a_dir.write_text("{}", encoding="utf-8")
    before = _tree(tmp_path)

    code, payload, err = _cli(capsys, *_argv(template, not_a_dir, other))

    assert code == 1
    assert payload == {"status": "error", "message": f"run directory not found: {not_a_dir}"}
    assert err == ""
    assert _tree(tmp_path) == before


_REQUIREMENTS = "checks:\n  - {id: w, type: dimension, target: obj.plate.bbox.size.x, equals: 10}\n"
_DIAGNOSTICS = json.dumps({"status": "ok", "exports": [], "published": [], "features": []})
_SPATIAL = json.dumps({"objects": [], "features": []})


# (command, files present in the run directory, the file the error names)
_MISSING_ARTIFACTS = [
    pytest.param("inspect", {}, "diagnostics.json", id="inspect"),
    pytest.param("render", {}, "diagnostics.json", id="render-neither"),
    pytest.param("shots", {}, "diagnostics.json", id="shots"),
    pytest.param("evaluate", {"diagnostics.json": _DIAGNOSTICS}, "spatial.json", id="evaluate"),
    pytest.param("bom", {}, "diagnostics.json", id="bom-empty"),
    pytest.param("bom", {"diagnostics.json": _DIAGNOSTICS}, "spatial.json", id="bom-no-spatial"),
]


@pytest.mark.parametrize(("command", "files", "missing"), _MISSING_ARTIFACTS)
def test_missing_run_artifact_is_a_named_error(tmp_path, monkeypatch, capsys, command, files, missing):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requirements.yaml").write_text(_REQUIREMENTS, encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    for name, text in files.items():
        (run_dir / name).write_text(text, encoding="utf-8")
    before = _tree(tmp_path)

    code, payload, err = _cli(capsys, command, str(run_dir))

    assert code == 1
    assert payload == {"status": "error", "message": f"run directory {run_dir} has no {missing}"}
    assert err == ""
    assert _tree(tmp_path) == before


def test_render_without_diagnostics_reads_an_existing_spatial_json(tmp_path, capsys):
    """render only needs diagnostics.json to make a missing spatial.json."""

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(_SPATIAL, encoding="utf-8")

    code, payload, err = _cli(capsys, "render", str(run_dir))

    assert code == 0, payload
    assert payload["status"] == "ok"
    assert (run_dir / "views" / "contact.png").exists()


def test_sweep_without_a_source_snapshot_fails_the_check_naming_it(tmp_path, capsys):
    """sweep re-runs source_snapshot.py; without it each parametric check
    fails alone with an error naming the file, and nothing escapes."""

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(
        "checks:\n"
        "  - id: stack\n"
        "    type: parametric\n"
        "    params: [{width: 10}]\n"
        "    checks:\n"
        "      - {id: w, type: dimension, target: obj.plate.bbox.size.x, equals: 10}\n",
        encoding="utf-8",
    )

    code, payload, err = _cli(capsys, "sweep", str(run_dir), "--requirements", str(requirements))

    assert code == 1
    assert payload["status"] == "fail"
    [record] = payload["sweeps"]
    assert record["status"] == "fail"
    assert "source_snapshot.py" in record["error"]
    assert err == ""
