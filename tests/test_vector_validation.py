"""ADR 0072: a 3-vector from a user is validated instead of truncated.

``shared.require_vector3`` is the one validator. The tests drive each site
through its public path: a requirement check (``evaluate_run``), ``cadx
compare``, and ``cadx run`` of kernel-free synthetic designs.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from cadx.compare import compare_runs
from cadx.evaluate import evaluate_run
from cadx.placement import placement_position, placement_record
from cadx.shared import require_vector3

REPO_ROOT = Path(__file__).resolve().parents[1]


class _VectorLike:
    """A build123d ``Vector`` stand-in: components on ``X``, ``Y``, ``Z``."""

    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z


class _LocationLike:
    def __init__(self, position, orientation=None):
        self.position = position
        self.orientation = orientation


# --- the validator -----------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [[1, 2, 3], (1.0, 2.0, 3.0), _VectorLike(1, 2, 3), iter([1, 2, 3])],
    ids=["list", "tuple", "vector", "iterable"],
)
def test_valid_vectors_become_three_floats(value):
    result = require_vector3(value, "anything")
    assert result == [1.0, 2.0, 3.0]
    assert all(type(component) is float for component in result)


def test_numpy_array_and_scalars_are_accepted():
    numpy = pytest.importorskip("numpy")
    assert require_vector3(numpy.array([1, 2, 3]), "p") == [1.0, 2.0, 3.0]
    assert require_vector3([numpy.float64(0.5), numpy.int64(2), 3], "p") == [0.5, 2.0, 3.0]


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ([1, 2], "2 components"),
        ([1, 2, 3, 4], "4 components"),
        (5, "not a sequence"),
        ("123", "not a sequence"),
        ({"x": 1, "y": 2, "z": 3}, "not a sequence"),
        (None, "not a sequence"),
        ([True, 0, 0], "not a number"),
        ([1, "2", 3], "not a number"),
        ([None, 0, 0], "not a number"),
        ([math.nan, 0, 0], "not finite"),
        ([0, math.inf, 0], "not finite"),
        (_VectorLike(0, 0, math.nan), "not finite"),
    ],
)
def test_invalid_vectors_raise_naming_field_and_value(value, reason):
    with pytest.raises(ValueError) as info:
        require_vector3(value, "object 'arm' placement position")
    message = str(info.value)
    assert message.startswith("object 'arm' placement position")
    assert reason in message
    assert repr(value) in message


# --- evaluate: feature_alignment ---------------------------------------------


def _evaluate(tmp_path, spatial, checks):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(yaml.safe_dump({"checks": checks}), encoding="utf-8")
    evaluate_run(run_dir, requirements)
    return {check["id"]: check for check in json.loads((run_dir / "checks.json").read_text())["checks"]}


def _plate():
    return {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [40, 20, 4], "size": [40, 20, 4]}}


def _hole(feature_id, center, axis=(0, 0, 1)):
    return {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "source_object": "obj.plate",
        "center": list(center),
        "axis": list(axis),
        "diameter": 5.0,
    }


@pytest.mark.parametrize(
    ("field", "bad_hole"),
    [
        ("axis", _hole("feat.b", [10, 10, 2], axis=[True, False, False])),
        ("axis", _hole("feat.b", [10, 10, 2], axis=[0, 0, "1"])),
        # A NaN center can no longer arrive: spatial.json holding NaN is
        # rejected when read (ADR 0084, tests/test_check_vector_inputs.py).
        ("center", _hole("feat.b", [None, 10, 2])),
    ],
)
def test_feature_alignment_names_the_bad_field_and_other_checks_run(tmp_path, field, bad_hole):
    spatial = {"objects": [_plate()], "features": [_hole("feat.a", [10, 10, 0]), bad_hole]}
    checks = _evaluate(
        tmp_path,
        spatial,
        [
            {"id": "coaxial", "type": "feature_alignment", "features": [{"id": "feat.a"}, {"id": "feat.b"}]},
            {"id": "width", "type": "dimension", "target": "obj.plate.bbox.size.x", "equals": 40},
        ],
    )

    assert checks["coaxial"]["status"] == "fail"
    assert "ValueError" in checks["coaxial"]["error"]
    assert f"feature 'feat.b' {field}" in checks["coaxial"]["error"]
    assert checks["width"]["status"] == "pass"


# --- dfm: min_web ------------------------------------------------------------


def test_min_web_with_a_two_component_center_fails_naming_it(tmp_path):
    spatial = {"objects": [_plate()], "features": [_hole("feat.a", [10, 10, 2]), _hole("feat.b", [30, 10])]}
    rules = [{"rule": "min_web", "min": 1.0}]
    checks = _evaluate(tmp_path, spatial, [{"id": "web", "type": "manufacturability", "rules": rules}])

    assert checks["web"]["status"] == "fail"
    assert "feature 'feat.b' center" in checks["web"]["error"]
    assert "2 components" in checks["web"]["error"]


def test_min_web_with_valid_centers_is_unchanged(tmp_path):
    spatial = {"objects": [_plate()], "features": [_hole("feat.a", [10, 10, 2]), _hole("feat.b", [16, 10, 2])]}
    rules = [{"rule": "min_web", "min": 2.0}]
    checks = _evaluate(tmp_path, spatial, [{"id": "web", "type": "manufacturability", "rules": rules}])

    # 6 mm between centers minus two 2.5 mm radii leaves a 1 mm web.
    assert checks["web"]["status"] == "fail"
    assert "error" not in checks["web"]
    assert checks["web"]["violations"][0]["observed"] == pytest.approx(1.0)


# --- compare -----------------------------------------------------------------


def _write_spatial(path: Path, objects) -> Path:
    path.mkdir()
    (path / "spatial.json").write_text(json.dumps({"objects": objects, "features": []}), encoding="utf-8")
    return path


def test_compare_rejects_a_two_component_metric_naming_object_and_side(tmp_path):
    good = _plate()
    bad = dict(_plate(), bbox={"min": [0, 0], "max": [40, 20, 4], "size": [40, 20, 4]})
    with pytest.raises(ValueError) as info:
        compare_runs(_write_spatial(tmp_path / "l", [good]), _write_spatial(tmp_path / "r", [bad]))
    assert "obj.plate bbox.min (right run)" in str(info.value)


def test_compare_bbox_center_validates_a_max_the_other_run_lacks(tmp_path):
    # bbox.max is one-sided, so only the center computation reads the left max.
    left = dict(_plate(), bbox={"min": [0, 0, 0], "max": [40, 20]})
    right = dict(_plate(), bbox={"min": [0, 0, 0]})
    with pytest.raises(ValueError) as info:
        compare_runs(_write_spatial(tmp_path / "l", [left]), _write_spatial(tmp_path / "r", [right]))
    assert "obj.plate bbox.max (left run)" in str(info.value)


def _run_cadx(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


def test_cli_compare_bad_vector_is_exit_2_json_error_without_traceback(tmp_path):
    bad = dict(_plate(), placement={"position": [1, 2], "orientation": [0, 0, 0]})
    left = _write_spatial(tmp_path / "l", [_plate() | {"placement": {"position": [0, 0, 0]}}])
    right = _write_spatial(tmp_path / "r", [bad])

    result = _run_cadx(tmp_path, "compare", str(left), str(right))

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert "obj.plate placement.position (right run)" in payload["message"]
    assert result.stderr == ""


# --- placement and normalize -------------------------------------------------


def test_placement_position_accepts_every_valid_form():
    assert placement_position(None) is None
    # A mapping without "position" is an error since ADR 0081
    # (tests/test_placement_interpretation.py).
    assert placement_position([1, 2, 3]) == [1.0, 2.0, 3.0]
    assert placement_position({"position": (1, 2, 3)}) == [1.0, 2.0, 3.0]
    assert placement_position(_LocationLike(_VectorLike(1, 2, 3))) == [1.0, 2.0, 3.0]


@pytest.mark.parametrize(
    ("placement", "field"),
    [
        ([5, 2], "placement"),
        ((5, 2, 0, 1), "placement"),
        ({"position": [5, 2]}, "placement position"),
        (_LocationLike(_VectorLike(math.inf, 0, 0)), "placement position"),
    ],
)
def test_placement_position_rejects_wrong_vectors(placement, field):
    with pytest.raises(ValueError) as info:
        placement_position(placement, "object 'arm' placement")
    assert str(info.value).startswith(f"object 'arm' {field}")


def test_placement_record_validates_a_mapping_orientation():
    assert placement_record({"position": [1, 2, 3]}) == {"position": [1.0, 2.0, 3.0], "orientation": [0.0, 0.0, 0.0]}
    with pytest.raises(ValueError) as info:
        placement_record({"position": [1, 2, 3], "orientation": [0, 90]}, "object 'arm' placement")
    assert str(info.value).startswith("object 'arm' placement orientation")


def _run_design(tmp_path: Path, body: str):
    (tmp_path / "design.py").write_text(body, encoding="utf-8")
    result = _run_cadx(tmp_path, "run", str(tmp_path / "design.py"))
    payload = json.loads(result.stdout)
    run_dir = tmp_path / payload["artifact_dir"]
    diagnostics = json.loads((run_dir / "diagnostics.json").read_text(encoding="utf-8"))
    return result, payload, diagnostics


_BLOCK = '{"bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}}'


@pytest.mark.parametrize(
    ("publication", "field"),
    [
        (f'publish("arm", {_BLOCK}, placement={{"position": [5, 2]}})', "object 'arm' placement position"),
        (f'publish("arm", {_BLOCK}, placement=[5, 2])', "object 'arm' placement"),
        (
            f'publish("arm", {_BLOCK}, placement={{"position": [5, 2, 0], "orientation": [0, 9]}})',
            "object 'arm' placement orientation",
        ),
        ('publish("arm", {"bbox": {"min": [0, 0], "max": [10, 10, 10]}})', "object 'arm' bbox.min"),
        (
            'publish("arm", {"bbox": {"min": [0, 0, 0], "max": [10, 10]}}, placement=[1, 0, 0])',
            "object 'arm' bbox.max",
        ),
    ],
)
def test_run_fails_naming_the_object_and_field(tmp_path, publication, field):
    result, payload, diagnostics = _run_design(
        tmp_path, f"from cadx import publish\n\n\ndef build(params):\n    {publication}\n"
    )

    assert result.returncode == 1
    assert payload["status"] == "error"
    assert diagnostics["errors"][0]["type"] == "ValueError"
    assert field in diagnostics["errors"][0]["message"]


def test_valid_synthetic_placement_is_unchanged(tmp_path):
    result, payload, diagnostics = _run_design(
        tmp_path,
        f"from cadx import publish\n\n\ndef build(params):\n"
        f'    publish("arm", {_BLOCK}, placement={{"position": [5, 2, 1]}})\n',
    )
    assert result.returncode == 0, result.stderr
    (arm,) = diagnostics["published"]
    assert arm["bbox"] == {"min": [5.0, 2.0, 1.0], "max": [15.0, 12.0, 11.0], "size": [10.0, 10.0, 10.0]}


@pytest.mark.parametrize(
    ("frames", "field"),
    [
        ('anchor={"position": [0, 0]}, target=[0, 0, 5]', "mate of 'arm' anchor position"),
        ('anchor=[0, 0, 0], target=[0, 5]', "mate of 'arm' target"),
    ],
)
def test_bad_mate_frame_is_a_mate_failed_warning_naming_the_field(tmp_path, frames, field):
    result, payload, diagnostics = _run_design(
        tmp_path,
        "from cadx import mate, publish\n\n\ndef build(params):\n"
        f'    publish("base", {_BLOCK})\n'
        f'    publish("arm", {_BLOCK}, mate=mate(to="base", {frames}))\n',
    )

    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["label"] == "arm"
    assert field in warning["message"]
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert "placement" not in arm


# --- obj.<label>.center point references (coordinator follow-up to ADR 0072) ---


@pytest.mark.parametrize("corner", ["min", "max"])
def test_center_reference_rejects_a_short_bbox_corner(tmp_path, corner):
    camera = {"id": "obj.cam", "label": "cam", "bbox": {"min": [0, 0, 0], "max": [2, 2, 2]}}
    camera["bbox"][corner] = [1, 1]
    check = {
        "id": "sees",
        "type": "view_cone",
        "apex": "obj.cam.center",
        "axis": [1, 0, 0],
        "half_angle_deg": 30,
        "targets": [[10, 0, 0]],
    }

    record = _evaluate(tmp_path, {"objects": [camera, _plate()], "features": []}, [check])["sees"]

    assert record["status"] == "fail"
    assert f"bbox.{corner}" in record["error"]
    assert "'cam'" in record["error"]


def test_center_reference_with_a_valid_bbox_is_the_midpoint(tmp_path):
    camera = {"id": "obj.cam", "label": "cam", "bbox": {"min": [0, -1, -1], "max": [2, 1, 1]}}
    check = {
        "id": "sees",
        "type": "view_cone",
        "apex": "obj.cam.center",
        "axis": [1, 0, 0],
        "half_angle_deg": 30,
        "targets": [[10, 0, 0]],
    }

    record = _evaluate(tmp_path, {"objects": [camera], "features": []}, [check])["sees"]

    assert record["status"] == "pass"
    assert record["apex"] == [1.0, 0.0, 0.0]
