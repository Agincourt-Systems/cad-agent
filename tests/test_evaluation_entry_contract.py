"""ADR 0078: the evaluation entry contract.

An unknown check ``type`` fails alone (C4), a check that would check nothing
is invalid (C3), and a failed evaluation leaves no result file behind (C5).
Kernel-free and in-process through ``cadx.cli.main``; the one design run
publishes plain dict geometry.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.cli import main
from cadx.evaluate import evaluate_run, sweep_run
from cadx.files import RequirementsFileError, RunDirectoryError

KNOWN_TYPES = (
    "bend, center_of_mass, clearance, dimension, feature_alignment, feature_count, feature_dimension, "
    "interference, manufacturability, parametric, stability, topology, view_cone"
)

_GOOD = {"id": "good", "type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10}
_SUB = {"id": "w", "type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10}

DESIGN = """
from cadx import publish


def build(params):
    publish("left", {"bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}}, role="final")
"""


def _box(label: str, low: list[float], high: list[float]) -> dict:
    size = [hi - lo for lo, hi in zip(low, high, strict=True)]
    return {"id": f"obj.{label}", "label": label, "bbox": {"min": low, "max": high, "size": size}}


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spatial = {"objects": [_box("left", [0, 0, 0], [10, 10, 10]), _box("right", [15, 0, 0], [25, 10, 10])], "features": []}
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    return run_dir


def _requirements(tmp_path: Path, checks: list) -> Path:
    path = tmp_path / "requirements.yaml"
    path.write_text(json.dumps({"checks": checks}), encoding="utf-8")  # JSON is YAML
    return path


def _cli(capsys, *args: str) -> tuple[int, dict, str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.err


def _evaluate(tmp_path: Path, capsys, checks: list) -> tuple[int, dict, dict, str]:
    """Run ``cadx evaluate``; return exit code, payload, checks.json records by id, stderr."""

    run_dir = _run_dir(tmp_path)
    code, payload, err = _cli(capsys, "evaluate", str(run_dir), "--requirements", str(_requirements(tmp_path, checks)))
    records = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    return code, payload, {record["id"]: record for record in records}, err


# --- C4: an unknown type fails alone ------------------------------------------


@pytest.mark.parametrize(
    ("check_type", "expected"),
    [
        pytest.param("bogus", "unknown check type 'bogus'; known types: " + KNOWN_TYPES, id="no-near-miss"),
        pytest.param(
            "dimenson",
            "unknown check type 'dimenson' (did you mean 'dimension'?); known types: " + KNOWN_TYPES,
            id="near-miss",
        ),
        pytest.param(
            "symmetry",
            "check type 'symmetry' is specified but not implemented; known types: " + KNOWN_TYPES,
            id="symmetry",
        ),
        pytest.param(
            "visual",
            "check type 'visual' is specified but not implemented; known types: " + KNOWN_TYPES,
            id="visual",
        ),
        pytest.param(3, "unknown check type 3; known types: " + KNOWN_TYPES, id="not-a-string"),
        pytest.param(["dimension"], "unknown check type ['dimension']; known types: " + KNOWN_TYPES, id="unhashable"),
    ],
)
def test_unknown_type_fails_alone_and_the_rest_still_evaluate(tmp_path, capsys, check_type, expected):
    code, payload, records, err = _evaluate(tmp_path, capsys, [{"id": "x", "type": check_type, "target": 1}, _GOOD])

    assert code == 1
    assert err == ""
    assert payload["status"] == "fail"
    assert payload["failed"] == ["x"]
    assert records["x"] == {"id": "x", "type": check_type, "status": "fail", "error": expected}
    assert records["good"]["status"] == "pass"


def test_unknown_type_is_printed_in_the_report(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    main(["evaluate", str(run_dir), "--requirements", str(_requirements(tmp_path, [{"id": "x", "type": "bogus"}]))])
    capsys.readouterr()

    assert "error: unknown check type 'bogus'" in (run_dir / "report.md").read_text(encoding="utf-8")


def test_parametric_sub_check_of_unknown_type_fails_before_any_set_runs(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    earlier = run_dir / "sweeps" / "stack" / "keep.txt"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("earlier sweep", encoding="utf-8")
    check = {"id": "stack", "type": "parametric", "params": [{}], "checks": [{"id": "s", "type": "symetry"}]}
    requirements = _requirements(tmp_path, [check, _GOOD])

    code, payload, err = _cli(capsys, "evaluate", str(run_dir), "--requirements", str(requirements))

    assert (code, payload["failed"], err) == (1, ["stack"], "")
    records = {r["id"]: r for r in json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]}
    assert records["stack"]["status"] == "fail"
    assert "checks[0] ('s'): unknown check type 'symetry' (did you mean 'symmetry'?)" not in records["stack"]["error"]
    assert "checks[0] ('s'): unknown check type 'symetry'" in records["stack"]["error"]
    assert "sets" not in records["stack"]
    assert records["good"]["status"] == "pass"
    # No set ran: the earlier sweep is untouched (ADR 0060 decision 5).
    assert earlier.read_text(encoding="utf-8") == "earlier sweep"


def test_sweep_fails_a_parametric_check_with_an_unknown_sub_check(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    check = {"id": "stack", "type": "parametric", "params": [{}], "checks": [{"id": "s", "type": "bogus"}]}

    code, payload, err = _cli(capsys, "sweep", str(run_dir), "--requirements", str(_requirements(tmp_path, [check])))

    assert (code, payload["status"], payload["failed"], err) == (1, "fail", ["stack"], "")
    assert "checks[0] ('s'): unknown check type 'bogus'" in payload["sweeps"][0]["error"]
    assert not (run_dir / "sweeps").exists()


def test_sweep_fails_an_entry_it_cannot_classify_and_skips_known_non_parametric_ones(tmp_path, capsys):
    """A misspelt ``parametrc`` might have been a sweep, so it fails; a known
    non-parametric check is still skipped (decision 4)."""

    run_dir = _run_dir(tmp_path)
    entries = [_GOOD, {"id": "typo", "type": "parametrc", "params": [{}], "checks": [_SUB]}, "not a mapping"]

    code, payload, err = _cli(capsys, "sweep", str(run_dir), "--requirements", str(_requirements(tmp_path, entries)))

    assert (code, payload["status"], err) == (1, "fail", "")
    assert payload["failed"] == ["typo", "check[2]"]
    assert [sweep["id"] for sweep in payload["sweeps"]] == ["typo", "check[2]"]
    assert "did you mean 'parametric'?" in payload["sweeps"][0]["error"]
    assert not (run_dir / "checks.json").exists()


def test_sweep_with_only_known_non_parametric_checks_is_still_a_file_error(tmp_path):
    with pytest.raises(RequirementsFileError, match="defines no parametric checks"):
        sweep_run(_run_dir(tmp_path), _requirements(tmp_path, [_GOOD]))


def test_loop_hands_an_unknown_type_to_the_agent_as_a_failed_check(tmp_path, monkeypatch, capsys):
    """Before ADR 0078 the loop aborted with a traceback at iteration 1."""

    monkeypatch.chdir(tmp_path)
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    _requirements(tmp_path, [{"id": "x", "type": "bogus"}, _GOOD])

    code, payload, err = _cli(
        capsys, "loop", "design.py", "--max-iterations", "2", "--agent-command", "printenv CADX_CHECKS_PATH"
    )

    assert (code, payload["status"], payload["reason"], err) == (1, "fail", "max_iterations", "")
    record = json.loads((tmp_path / "artifacts" / "loop.json").read_text(encoding="utf-8"))
    first = record["iterations"][0]
    assert first["evaluation"]["failed"] == ["x"]
    checks_path = first["agent_command"]["stdout"].strip()
    by_id = {r["id"]: r for r in json.loads(Path(checks_path).read_text(encoding="utf-8"))["checks"]}
    assert by_id["x"]["error"].startswith("unknown check type 'bogus'")
    assert by_id["good"]["status"] == "pass"


# --- C3: a check that would check nothing is invalid --------------------------


@pytest.mark.parametrize(
    ("check", "fragments"),
    [
        pytest.param(
            {"id": "bad", "type": "parametric", "params": [{}], "checks": []},
            ["key 'checks' is an empty list; there is nothing to check"],
            id="parametric-empty-checks",
        ),
        pytest.param(
            {"id": "bad", "type": "parametric", "params": [{}]},
            ["missing required key 'checks'"],
            id="parametric-no-checks",
        ),
        pytest.param(
            {"id": "bad", "type": "parametric", "params": [{}], "checks": [], "fail_on_range_violation": True},
            ["key 'checks' is an empty list"],
            id="parametric-range-only",
        ),
        pytest.param(
            {"id": "bad", "type": "parametric", "params": [], "checks": [_SUB]},
            ["key 'params' is an empty list"],
            id="parametric-no-sets",
        ),
        pytest.param(
            {"id": "bad", "type": "interference", "between": []},
            ["key 'between' is an empty list; there is nothing to check"],
            id="interference-empty-between",
        ),
        pytest.param(
            {"id": "bad", "type": "interference", "between": ["obj.left"]},
            ["key 'between' has 1 item; at least 2 are needed, or there is nothing to check"],
            id="interference-one-object",
        ),
    ],
)
def test_a_check_that_would_check_nothing_fails(tmp_path, capsys, check, fragments):
    code, payload, records, err = _evaluate(tmp_path, capsys, [check, _GOOD])

    assert (code, payload["failed"], err) == (1, ["bad"], "")
    assert records["bad"]["status"] == "fail"
    for fragment in fragments:
        assert fragment in records["bad"]["error"], records["bad"]["error"]
    assert "sets" not in records["bad"]
    assert records["good"]["status"] == "pass"
    assert not (tmp_path / "run" / "sweeps").exists()


@pytest.mark.parametrize(
    ("between", "status"),
    [(["obj.left", "obj.right"], "pass"), (["obj.left", "obj.right", "obj.left"], "fail")],
    ids=["two-apart", "three-with-a-repeat"],
)
def test_interference_with_two_or_more_objects_still_evaluates(tmp_path, capsys, between, status):
    _, _, records, _ = _evaluate(tmp_path, capsys, [{"id": "i", "type": "interference", "between": between}])

    assert records["i"]["status"] == status
    assert "error" not in records["i"]


def test_sweep_fails_a_parametric_check_with_no_sub_checks(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    check = {"id": "stack", "type": "parametric", "params": [{}], "checks": []}

    code, payload, _ = _cli(capsys, "sweep", str(run_dir), "--requirements", str(_requirements(tmp_path, [check])))

    assert (code, payload["status"]) == (1, "fail")
    assert "key 'checks' is an empty list" in payload["sweeps"][0]["error"]
    assert not (run_dir / "sweeps").exists()


# --- C5: a failed evaluation leaves no result file ----------------------------


def _earlier_result(run_dir: Path) -> None:
    (run_dir / "checks.json").write_text(json.dumps({"status": "pass", "checks": []}), encoding="utf-8")
    (run_dir / "report.md").write_text("Status: PASS\n", encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    ["checks: []\n", "chekcs:\n  - {id: w, type: dimension, target: x, equals: 1}\n", "checks: [\n"],
    ids=["no-checks", "unknown-key", "unparsable"],
)
def test_requirements_file_error_removes_the_earlier_result(tmp_path, capsys, text):
    run_dir = _run_dir(tmp_path)
    _earlier_result(run_dir)
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(text, encoding="utf-8")

    code, payload, err = _cli(capsys, "evaluate", str(run_dir), "--requirements", str(requirements))

    assert (code, payload["status"], err) == (1, "error", "")
    assert not (run_dir / "checks.json").exists()
    assert not (run_dir / "report.md").exists()
    assert (run_dir / "spatial.json").exists()


def test_missing_requirements_file_removes_the_earlier_result(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    run_dir = _run_dir(tmp_path)
    _earlier_result(run_dir)

    code, payload, _ = _cli(capsys, "evaluate", str(run_dir))

    assert (code, payload["message"]) == (1, "requirements file not found: requirements.yaml")
    assert not (run_dir / "checks.json").exists()
    assert not (run_dir / "report.md").exists()


def test_missing_spatial_json_removes_the_earlier_result(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    (run_dir / "spatial.json").unlink()
    _earlier_result(run_dir)

    code, payload, err = _cli(capsys, "evaluate", str(run_dir), "--requirements", str(_requirements(tmp_path, [_GOOD])))

    assert (code, payload, err) == (1, {"status": "error", "message": f"run directory {run_dir} has no spatial.json"}, "")
    assert not (run_dir / "checks.json").exists()
    assert not (run_dir / "report.md").exists()


def test_unreadable_spatial_json_removes_the_earlier_result(tmp_path):
    run_dir = _run_dir(tmp_path)
    (run_dir / "spatial.json").write_text("{not json", encoding="utf-8")
    _earlier_result(run_dir)

    with pytest.raises(ValueError):
        evaluate_run(run_dir, _requirements(tmp_path, [_GOOD]))

    assert not (run_dir / "checks.json").exists()
    assert not (run_dir / "report.md").exists()


def test_missing_run_directory_raises_before_touching_anything(tmp_path):
    with pytest.raises(RunDirectoryError, match="run directory not found"):
        evaluate_run(tmp_path / "gone", _requirements(tmp_path, [_GOOD]))
    assert not (tmp_path / "gone").exists()


def test_a_successful_evaluation_replaces_the_earlier_result(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    _earlier_result(run_dir)

    code, payload, _ = _cli(capsys, "evaluate", str(run_dir), "--requirements", str(_requirements(tmp_path, [_GOOD])))

    assert (code, payload["status"]) == (0, "pass")
    assert [c["id"] for c in json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]] == ["good"]
    assert "Checks: 1/1 passed" in (run_dir / "report.md").read_text(encoding="utf-8")


def test_sweep_error_leaves_the_evaluate_result_alone(tmp_path, capsys):
    """checks.json belongs to evaluate; a sweep failure says nothing about it."""

    run_dir = _run_dir(tmp_path)
    _earlier_result(run_dir)

    code, payload, _ = _cli(capsys, "sweep", str(run_dir), "--requirements", str(_requirements(tmp_path, [_GOOD])))

    assert (code, payload["status"]) == (1, "error")
    assert (run_dir / "checks.json").exists()
    assert (run_dir / "report.md").exists()
