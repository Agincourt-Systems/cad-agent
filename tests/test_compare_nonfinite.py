"""``cadx compare`` on NaN and infinite values: no false agreement, strict JSON out.

Python's ``json`` reads ``NaN``, ``Infinity``, and ``-Infinity``, so a
``spatial.json`` or ``checks.json`` can hold them. A locating fact that is not
a finite number never makes two feature records agree, a non-finite field
value is never "unchanged", a non-finite object metric is an error (as a
non-finite vector metric already was, ADR 0072), and the report never holds a
``NaN`` or ``Infinity`` token.
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

from cadx import cli
from cadx.compare import compare_runs

NAN, INF = float("nan"), float("inf")
NON_FINITE = [NAN, INF, -INF]
_SPELLING = {"nan": "NaN", "inf": "Infinity", "-inf": "-Infinity"}


def _hole(n, x, **overrides):
    record = {
        "id": f"feat.auto_plate_cylindrical_hole_{n}",
        "kind": "cylindrical_hole",
        "source_object": "obj.plate",
        "center": [x, 10.0, 2.0],
        "axis": [0.0, 0.0, 1.0],
        "diameter": 5.0,
        "through": True,
        "detected": True,
    }
    record.update(overrides)
    return record


def _datum(n, normal):
    return {
        "id": f"feat.auto_plate_planar_datum_{n}", "kind": "planar_datum", "source_object": "obj.plate",
        "center": [40.0, 10.0, 4.0], "normal": normal, "area": 100.0, "detected": True,
    }


def _hid(n):
    return f"feat.auto_plate_cylindrical_hole_{n}"


def _plate(**mass_properties):
    return {
        "id": "obj.plate",
        "bbox": {"min": [0.0, 0.0, 0.0], "max": [80.0, 20.0, 4.0], "size": [80.0, 20.0, 4.0]},
        "mass_properties": {"volume": 800.0, **mass_properties},
    }


def _write_runs(tmp_path, left_features, right_features, left_objects=None, right_objects=None):
    runs = []
    for name, features, objects in (("left", left_features, left_objects), ("right", right_features, right_objects)):
        run = tmp_path / name
        run.mkdir()
        spatial = {"objects": objects or [_plate()], "features": list(features)}
        (run / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
        runs.append(run)
    return runs


def _compare(tmp_path, left, right, **objects):
    return compare_runs(*_write_runs(tmp_path, left, right, **objects))


def _strict(result):
    """The report as strict JSON; raises ValueError on a NaN or infinity."""

    return json.dumps(result, allow_nan=False)


# --- pairing: a non-finite locating fact never agrees ------------------------


@pytest.mark.parametrize("value", NON_FINITE, ids=str)
@pytest.mark.parametrize("fact", ["center", "axis", "diameter"])
def test_non_finite_locating_fact_does_not_pair_by_geometry(tmp_path, value, fact):
    # Hole 1 on the left and hole 2 on the right agree in every other
    # locating fact. With different ids, only geometry could pair them.
    left = _hole(1, 50.0)
    if fact == "diameter":
        left["diameter"] = value
    else:
        left[fact] = [value] + left[fact][1:]
    features = _compare(tmp_path, [left], [_hole(2, 50.0)])["changes"]["features"]

    assert features["renumbered"] == {}
    assert features["removed"] == [_hid(1)] and features["added"] == [_hid(2)]


@pytest.mark.parametrize("value", NON_FINITE, ids=str)
def test_non_finite_normal_does_not_pair_by_geometry(tmp_path, value):
    left, right = _datum(1, [0.0, 0.0, value]), _datum(2, [0.0, 0.0, 1.0])
    features = _compare(tmp_path, [left], [right])["changes"]["features"]

    assert features["renumbered"] == {}
    assert len(features["removed"]) == len(features["added"]) == 1


def test_non_finite_on_both_sides_does_not_pair_by_geometry(tmp_path):
    left = _hole(1, 50.0, center=[NAN, 10.0, 2.0])
    right = _hole(2, 50.0, center=[NAN, 10.0, 2.0])
    features = _compare(tmp_path, [left], [right])["changes"]["features"]

    assert features["renumbered"] == {}
    assert features["removed"] == [_hid(1)] and features["added"] == [_hid(2)]


def test_non_finite_shape_fact_does_not_pair_by_displacement(tmp_path):
    # ADR 0080 pairs a moved record with a different id only when its shape
    # agrees. A NaN diameter is not the same shape, so the hole whose
    # diameter is NaN pairs only with its own id even though swapping
    # partners would move each hole less.
    left = [_hole(1, 0.0, diameter=NAN), _hole(2, 10.0)]
    right = [_hole(1, 9.0), _hole(2, 1.0)]
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["renumbered"] == {}
    assert sorted(features["changed"]) == [_hid(1), _hid(2)]


def test_non_finite_center_pairs_by_its_id(tmp_path):
    features = _compare(tmp_path, [_hole(1, NAN)], [_hole(1, 50.0)])["changes"]["features"]

    assert features["added"] == features["removed"] == [] and features["renumbered"] == {}
    assert features["changed"] == {_hid(1): {"center": {"left": ["NaN", 10.0, 2.0], "right": [50.0, 10.0, 2.0]}}}


# --- field comparison: never "unchanged", reported as a string ---------------


@pytest.mark.parametrize("value", NON_FINITE, ids=str)
def test_non_finite_value_on_both_sides_is_a_change(tmp_path, value):
    # NaN == NaN is false, and inf is not a measurement: the same token on
    # both sides is reported, not hidden as "unchanged".
    left = [_hole(1, 50.0, through=False, depth=value)]
    right = [_hole(1, 50.0, through=False, depth=value)]
    result = _compare(tmp_path, left, right)
    spelled = _SPELLING[str(value)]

    assert result["changes"]["features"]["changed"] == {_hid(1): {"depth": {"left": spelled, "right": spelled}}}
    assert result["summary"]["identical"] is False
    _strict(result)


def test_non_finite_values_nested_in_a_field_are_spelled_out(tmp_path):
    left = [{"id": "feat.pad", "kind": "pad", "bbox": {"min": [0.0, NAN, 0.0], "max": [1.0, 1.0, INF]}}]
    right = [{"id": "feat.pad", "kind": "pad", "bbox": {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, -INF]}}]
    result = _compare(tmp_path, left, right)

    assert result["changes"]["features"]["changed"]["feat.pad"]["bbox"] == {
        "left": {"min": [0.0, "NaN", 0.0], "max": [1.0, 1.0, "Infinity"]},
        "right": {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, "-Infinity"]},
    }
    _strict(result)


def test_non_finite_axis_compared_up_to_sign_is_a_change(tmp_path):
    # The id-paired record compares its axis up to sign; a NaN component
    # must not make the negated axis agree.
    left = [_hole(1, 50.0, axis=[NAN, 0.0, 1.0], diameter=6.0)]
    right = [_hole(1, 50.0, axis=[0.0, 0.0, -1.0], diameter=5.0)]
    changed = _compare(tmp_path, left, right)["changes"]["features"]["changed"]

    assert changed[_hid(1)]["axis"] == {"left": ["NaN", 0.0, 1.0], "right": [0.0, 0.0, -1.0]}


# --- object metrics: a non-finite number is an error -------------------------


@pytest.mark.parametrize("value", NON_FINITE + ["800"], ids=str)
@pytest.mark.parametrize("bad_side", ["left", "right"])
def test_non_finite_scalar_object_metric_names_object_metric_and_run(tmp_path, value, bad_side):
    bad = [_plate(volume=value)]
    objects = {"left_objects": bad} if bad_side == "left" else {"right_objects": bad}

    with pytest.raises(ValueError) as info:
        _compare(tmp_path, [], [], **objects)

    message = str(info.value)
    assert "obj.plate" in message and "mass_properties.volume" in message and f"{bad_side} run" in message


# --- checks.json statuses ------------------------------------------------------


def test_non_finite_check_status_is_spelled_out_and_a_change(tmp_path):
    runs = _write_runs(tmp_path, [], [])
    for run, status in zip(runs, (NAN, NAN), strict=True):
        (run / "checks.json").write_text(json.dumps({"checks": [{"id": "w", "status": status}]}), encoding="utf-8")
    result = compare_runs(*runs)

    assert result["changes"]["checks"]["changed"] == {"w": {"left": "NaN", "right": "NaN"}}
    _strict(result)


# --- through the CLI -----------------------------------------------------------


def test_cli_compare_output_is_strict_json_when_a_value_is_nan(tmp_path):
    left, right = _write_runs(tmp_path, [_hole(1, NAN)], [_hole(1, INF)])
    stdout, stderr = io.StringIO(), io.StringIO()

    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(["compare", str(left), str(right)])

    def reject(token):
        raise AssertionError(f"non-JSON token {token} in the compare output")

    payload = json.loads(stdout.getvalue(), parse_constant=reject)
    assert code == 0 and stderr.getvalue() == ""
    assert payload["changes"]["features"]["changed"][_hid(1)]["center"] == {
        "left": ["NaN", 10.0, 2.0], "right": ["Infinity", 10.0, 2.0],
    }
