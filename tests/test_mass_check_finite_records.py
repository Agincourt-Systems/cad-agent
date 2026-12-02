"""A ``stability`` or ``center_of_mass`` record never holds a non-finite number
(LOG 2026-12-01, proposal C2).

``checks.json`` is read by agents with strict JSON parsers, which reject
``Infinity`` and ``NaN``. An empty support list used to record a margin of
``-Infinity``; a non-finite scalar in the check, or a support point that is not
two finite numbers, now fails the one check with an error naming the field.
The tests drive ``cadx evaluate`` in process. Kernel-free.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from cadx.cli import main


INF = float("inf")
NAN = float("nan")
SPATIAL = {"objects": [], "assembly": {"center_of_mass": [5.0, 5.0, 2.0]}}
SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]


def _reject_constant(name: str) -> None:
    raise AssertionError(f"non-finite JSON constant {name}")


def _strict_loads(text: str) -> dict:
    return json.loads(text, parse_constant=_reject_constant)


def _evaluate(tmp_path: Path, checks: list[dict], capsys, spatial: dict | None = None) -> dict[str, dict]:
    """Run ``cadx evaluate`` and return the records by id, parsed strictly."""

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial or SPATIAL), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    # YAML, not JSON: only YAML can state .inf and .nan, as an author could.
    requirements.write_text(yaml.safe_dump({"checks": checks}), encoding="utf-8")
    main(["evaluate", str(run_dir), "--requirements", str(requirements)])
    _strict_loads(capsys.readouterr().out)
    payload = _strict_loads((run_dir / "checks.json").read_text(encoding="utf-8"))
    return {record["id"]: record for record in payload["checks"]}


def test_empty_support_fails_with_a_named_error(tmp_path, capsys):
    record = _evaluate(tmp_path, [{"id": "s", "type": "stability", "support": []}], capsys)["s"]
    assert record["status"] == "fail"
    assert "no support polygon" in record["error"]


@pytest.mark.parametrize(
    ("point", "reason"),
    [
        ([0], "1 components"),
        ([0, 0, 0], "3 components"),
        ([True, 0], "not a number"),
        (["1", "2"], "not a number"),
        ("ab", "not a sequence"),
        (5, "not a sequence"),
    ],
    ids=["one", "three", "bool", "strings", "string", "scalar"],
)
def test_bad_support_point_is_named(tmp_path, capsys, point, reason):
    support = [[0, 0], [10, 0], point]
    record = _evaluate(tmp_path, [{"id": "s", "type": "stability", "support": support}], capsys)["s"]
    assert record["status"] == "fail"
    assert "stability support[2]" in record["error"]
    assert reason in record["error"]


@pytest.mark.parametrize(("point", "location"), [([INF, 0], "[2][0]"), ([0, NAN], "[2][1]")], ids=["inf", "nan"])
def test_non_finite_support_point_fails_validation(tmp_path, capsys, point, location):
    # ADR 0084: requirement validation rejects it before check_stability runs.
    support = [[0, 0], [10, 0], point]
    record = _evaluate(tmp_path, [{"id": "s", "type": "stability", "support": support}], capsys)["s"]
    assert record["status"] == "fail"
    assert f"key 'support'{location} must be a finite number" in record["error"]


@pytest.mark.parametrize("field", ["min_margin", "com_height", "min_tip_angle_deg"])
@pytest.mark.parametrize("value", [INF, -INF, NAN], ids=["inf", "-inf", "nan"])
def test_non_finite_stability_scalar_is_named(tmp_path, capsys, field, value):
    check = {"id": "s", "type": "stability", "support": SQUARE, "com_height": 10, field: value}
    record = _evaluate(tmp_path, [check], capsys)["s"]
    assert record["status"] == "fail"
    # ADR 0084: requirement validation rejects it before check_stability runs.
    assert f"key {field!r} must be a finite number; got {value!r}" in record["error"]


@pytest.mark.parametrize("value", [INF, NAN], ids=["inf", "nan"])
def test_non_finite_center_of_mass_tolerance_is_named(tmp_path, capsys, value):
    check = {"id": "c", "type": "center_of_mass", "expected": [5, 5, 2], "tolerance": value}
    record = _evaluate(tmp_path, [check], capsys)["c"]
    assert record["status"] == "fail"
    assert f"key 'tolerance' must be a finite number; got {value!r}" in record["error"]


def test_margin_that_overflows_is_an_error(tmp_path, capsys):
    """Finite but huge coordinates must not overflow into an infinite margin."""

    spatial = {"objects": [], "assembly": {"center_of_mass": [-1e308, -1e308, 0.0]}}
    check = {"id": "s", "type": "stability", "support": [[1e308, 1e308]]}
    record = _evaluate(tmp_path, [check], capsys, spatial)["s"]
    assert record["status"] == "fail"
    assert "margin is not finite" in record["error"]


def test_valid_stability_record_is_unchanged(tmp_path, capsys):
    """Valid inputs keep their record: the ADR 0072 rule only adds failures."""

    check = {"id": "s", "type": "stability", "support": SQUARE, "min_margin": 1, "com_height": 10}
    record = _evaluate(tmp_path, [check], capsys)["s"]
    assert record == {
        "id": "s",
        "type": "stability",
        "status": "pass",
        "observed": [5.0, 5.0],
        "margin": 5.0,
        "support": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
        "tip_angle_deg": pytest.approx(26.565051177077994),
    }
