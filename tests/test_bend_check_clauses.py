"""A ``bend`` clause matches only a row that states the value
(LOG 2026-12-01, proposal C9).

``check_bend`` used to read a missing ``angle`` or ``inside_radius`` as 0, so
``angle: 0`` matched any row without an angle. A row value that is a boolean,
a string, or non-finite used to match by coincidence (``float(True) == 1``,
``float("90") == 90``) or echo NaN into ``checks.json``. A row with no value
now never matches; a malformed value fails the check naming the row and
field. A row that states ``inside_radius: 0`` (a sharp bend, ADR 0075) still
matches ``inside_radius: 0``. Kernel-free; drives ``cadx evaluate`` in process.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from cadx.cli import main


INF = float("inf")
NAN = float("nan")
BEND = {"label": "bracket", "angle": 90.0, "inside_radius": 2.0, "direction": "up"}


def _reject_constant(name: str) -> None:
    raise AssertionError(f"non-finite JSON constant {name}")


def _evaluate(tmp_path: Path, rows: list[dict], check: dict, capsys) -> dict:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spatial = {"objects": [{"label": "bracket"}]}
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    # json.dumps writes a NaN row value as the NaN token, which cadx rejects
    # when it reads bends.json (ADR 0084).
    (run_dir / "bends.json").write_text(json.dumps({"bends": rows}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(yaml.safe_dump({"checks": [{"id": "b", "type": "bend", **check}]}), encoding="utf-8")
    main(["evaluate", str(run_dir), "--requirements", str(requirements)])
    json.loads(capsys.readouterr().out, parse_constant=_reject_constant)
    text = (run_dir / "checks.json").read_text(encoding="utf-8")
    return json.loads(text, parse_constant=_reject_constant)["checks"][0]


@pytest.mark.parametrize("field", ["angle", "inside_radius"])
@pytest.mark.parametrize("absent", ["missing", "null"])
def test_row_without_the_value_does_not_match_zero(tmp_path, capsys, field, absent):
    row = dict(BEND)
    if absent == "missing":
        del row[field]
    else:
        row[field] = None
    record = _evaluate(tmp_path, [row], {field: 0}, capsys)
    assert record["status"] == "fail"
    assert "error" not in record


def test_row_stating_zero_inside_radius_matches_zero(tmp_path, capsys):
    record = _evaluate(tmp_path, [{**BEND, "inside_radius": 0.0}], {"inside_radius": 0}, capsys)
    assert record["status"] == "pass"


@pytest.mark.parametrize(
    ("value", "check_value", "reason"),
    [
        (True, 1, "not a number"),
        ("90", 90, "not a number"),
        ("abc", 90, "not a number"),
    ],
    ids=["bool", "numeric-string", "string"],
)
@pytest.mark.parametrize("field", ["angle", "inside_radius"])
def test_malformed_row_value_fails_naming_the_row(tmp_path, capsys, field, value, check_value, reason):
    rows = [BEND, {**BEND, field: value}]
    record = _evaluate(tmp_path, rows, {field: check_value, "tolerance": 0.5}, capsys)
    assert record["status"] == "fail"
    assert f"bends.json row 1 {field}" in record["error"]
    assert reason in record["error"]


@pytest.mark.parametrize(("value", "token"), [(NAN, "NaN"), (INF, "Infinity")], ids=["nan", "inf"])
@pytest.mark.parametrize("field", ["angle", "inside_radius"])
def test_non_finite_row_value_makes_the_bend_table_unreadable(tmp_path, capsys, field, value, token):
    """ADR 0084: a bends.json holding NaN or Infinity is not strict JSON."""

    record = _evaluate(tmp_path, [BEND, {**BEND, field: value}], {field: 90, "tolerance": 0.5}, capsys)
    assert record["status"] == "fail"
    assert record["error"].startswith("no bend table: ")
    assert f"bends[1].{field} is {token}" in record["error"]


def test_malformed_row_value_is_ignored_without_its_clause(tmp_path, capsys):
    """Only the fields a clause reads are judged; a count check still counts."""

    record = _evaluate(tmp_path, [BEND, {**BEND, "angle": "abc"}], {"count": 2}, capsys)
    assert record["status"] == "pass"


@pytest.mark.parametrize("field", ["angle", "inside_radius", "tolerance", "count"])
@pytest.mark.parametrize("value", [INF, -INF, NAN], ids=["inf", "-inf", "nan"])
def test_non_finite_check_value_is_named(tmp_path, capsys, field, value):
    check = {"angle": 90, field: value}
    record = _evaluate(tmp_path, [BEND], check, capsys)
    assert record["status"] == "fail"
    # ADR 0084: requirement validation rejects it before check_bend runs.
    assert f"key {field!r} must be a finite number; got {value!r}" in record["error"]


def test_boolean_check_value_is_rejected(tmp_path, capsys):
    record = _evaluate(tmp_path, [{**BEND, "angle": 1.0}], {"angle": True}, capsys)
    assert record["status"] == "fail"
    assert "'angle' must be a number" in record["error"]


def test_valid_bend_record_is_unchanged(tmp_path, capsys):
    rows = [BEND, {**BEND, "angle": 45.0, "direction": "down"}]
    check = {"count": 2, "angle": 45.2, "inside_radius": 2, "direction": "down", "tolerance": 0.5}
    record = _evaluate(tmp_path, rows, check, capsys)
    assert record == {
        "id": "b",
        "type": "bend",
        "status": "pass",
        "observed": {"count": 2, "bends": rows},
        "expected": {"count": 2, "angle": 45.2, "inside_radius": 2, "direction": "down"},
    }
