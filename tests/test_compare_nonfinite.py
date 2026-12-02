"""``cadx compare`` never compares a NaN or an infinity.

Python's ``json`` reads ``NaN``, ``Infinity``, and ``-Infinity``, and a NaN
locating fact once agreed with anything (``max(0.0, nan)`` is 0), so a record
holding one paired geometrically with any record (LOG 2026-12-01, D13).
``files.read_json`` now rejects such a file (ADR 0084), so ``compare`` stops
before pairing: the error names the file and the value's path, the CLI exits
2 as for its other input errors, and nothing non-finite reaches the report.
A scalar metric that is not a number at all is a named error too.
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

from cadx import cli
from cadx.compare import compare_runs
from cadx.files import ArtifactFileError

NON_FINITE = [float("nan"), float("inf"), float("-inf")]
_TOKEN = {"nan": "NaN", "inf": "Infinity", "-inf": "-Infinity"}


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


def _plate(**mass_properties):
    return {
        "id": "obj.plate",
        "bbox": {"min": [0.0, 0.0, 0.0], "max": [80.0, 20.0, 4.0], "size": [80.0, 20.0, 4.0]},
        "mass_properties": {"volume": 800.0, **mass_properties},
    }


def _write_run(run, features, objects=None, checks=None):
    run.mkdir()
    spatial = {"objects": objects or [_plate()], "features": list(features)}
    (run / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    if checks is not None:
        (run / "checks.json").write_text(json.dumps({"checks": checks}), encoding="utf-8")
    return run


def _runs(tmp_path, bad_side, good, bad):
    """Two runs; ``bad`` is the keyword set of the run on ``bad_side``."""

    sides = {"left": good, "right": good}
    sides[bad_side] = bad
    return [_write_run(tmp_path / name, **sides[name]) for name in ("left", "right")]


_GOOD = {"features": [_hole(1, 10.0)]}

# Each case: where the value sits, and the JSON path the error must name.
_PLACES = [
    (lambda v: {"features": [_hole(1, v)]}, "spatial.json", "features[0].center[0]"),
    (lambda v: {"features": [_hole(1, 10.0, axis=[0.0, v, 1.0])]}, "spatial.json", "features[0].axis[1]"),
    (lambda v: {"features": [_hole(1, 10.0, diameter=v)]}, "spatial.json", "features[0].diameter"),
    (lambda v: {"features": [_hole(1, 10.0, depth=v)]}, "spatial.json", "features[0].depth"),
    (lambda v: {"features": [_hole(1, 10.0)], "objects": [_plate(volume=v)]}, "spatial.json",
     "objects[0].mass_properties.volume"),
    (lambda v: {"features": [_hole(1, 10.0)], "objects": [_plate(center_of_mass=[1.0, v, 2.0])]}, "spatial.json",
     "objects[0].mass_properties.center_of_mass[1]"),
    (lambda v: {"features": [_hole(1, 10.0)], "checks": [{"id": "a", "status": v}]}, "checks.json",
     "checks[0].status"),
]
_PLACE_IDS = ["center", "axis", "diameter", "field", "scalar-metric", "vector-metric", "check-status"]


@pytest.mark.parametrize("value", NON_FINITE, ids=["nan", "inf", "-inf"])
@pytest.mark.parametrize("bad_side", ["left", "right"])
@pytest.mark.parametrize(("place", "filename", "path"), _PLACES, ids=_PLACE_IDS)
def test_non_finite_value_in_either_run_stops_compare_naming_the_file_and_path(
    tmp_path, place, filename, path, bad_side, value
):
    good = dict(_GOOD, checks=[{"id": "a", "status": "pass"}]) if filename == "checks.json" else _GOOD
    left, right = _runs(tmp_path, bad_side, good, place(value))

    with pytest.raises(ArtifactFileError) as raised:
        compare_runs(left, right)

    message = str(raised.value)
    assert message.startswith(str(tmp_path / bad_side / filename))
    assert f"{path} is {_TOKEN[repr(value)]}" in message


def test_a_nan_center_does_not_pair_with_a_record_it_would_once_have_matched(tmp_path):
    # The D13 case: before, hole 1 (NaN x) paired geometrically with hole 2
    # of the right run, whose other components match, and was reported as
    # renumbered. It is an error now, not a pairing.
    left = _write_run(tmp_path / "left", [_hole(1, float("nan"))])
    right = _write_run(tmp_path / "right", [_hole(1, 0.0), _hole(2, 10.0)])

    with pytest.raises(ValueError, match=r"features\[0\]\.center\[0\] is NaN"):
        compare_runs(left, right)


def test_cli_reports_a_non_finite_file_as_strict_json_with_exit_2(tmp_path):
    left = _write_run(tmp_path / "left", [_hole(1, float("nan"))])
    right = _write_run(tmp_path / "right", [_hole(1, 10.0)])
    stdout, stderr = io.StringIO(), io.StringIO()

    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(["compare", str(left), str(right)])

    def reject(token):
        raise AssertionError(f"non-JSON token {token} in the compare output")

    payload = json.loads(stdout.getvalue(), parse_constant=reject)
    assert code == 2 and stderr.getvalue() == ""
    assert payload["status"] == "error"
    assert "spatial.json is not strict JSON: features[0].center[0] is NaN" in payload["message"]


@pytest.mark.parametrize("bad_side", ["left", "right"])
@pytest.mark.parametrize("value", ["800", [800.0], {"mm3": 800.0}], ids=["string", "list", "mapping"])
def test_scalar_metric_that_is_not_a_number_names_object_metric_and_run(tmp_path, value, bad_side):
    left, right = _runs(tmp_path, bad_side, _GOOD, {"features": [_hole(1, 10.0)], "objects": [_plate(volume=value)]})

    with pytest.raises(ValueError) as raised:
        compare_runs(left, right)

    message = str(raised.value)
    assert message.startswith(f"obj.plate mass_properties.volume ({bad_side} run) must be a finite number")
