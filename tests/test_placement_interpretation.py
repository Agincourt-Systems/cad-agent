"""ADR 0081: a placement that is given and cannot be applied fails the run.

Before ADR 0081 an unrecognised placement (``placement=5``, a mapping
without ``position``) read as "no placement", and a ``located()`` that
raised left the shape unplaced while ``spatial.json`` recorded the requested
position. The kernel-free tests drive ``placement_position``,
``placed_object`` with stand-in shapes, and ``cadx run`` of dict
publications; the kernel tests run real build123d parts.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.placement import placed_object, placement_position

REPO_ROOT = Path(__file__).resolve().parents[1]
ARM = "object 'arm' placement"


class _LocationLike:
    """A build123d ``Location`` stand-in: a ``position`` 3-vector."""

    def __init__(self, position):
        self.position = position


class _Shape:
    """A build123d shape stand-in that records ``located`` calls."""

    def __init__(self, fail=None, is_null=False):
        self.fail = fail
        self.is_null = is_null
        self.calls = []

    def located(self, placement):
        self.calls.append(placement)
        if self.fail is not None:
            raise self.fail
        return ("placed", placement)


# --- placement_position: recognised forms ------------------------------------


@pytest.mark.parametrize(
    "placement",
    [5, 1.5, "up", object(), range(3), {1, 2, 3}],
    ids=["int", "float", "string", "object", "range", "set"],
)
def test_an_unrecognised_placement_is_an_error_listing_the_accepted_forms(placement):
    with pytest.raises(ValueError) as info:
        placement_position(placement, ARM)
    message = str(info.value)
    assert message.startswith(f"{ARM} {placement!r} is not a placement")
    for form in ("Location", "'position'", "[x, y, z]"):
        assert form in message


def test_a_numpy_array_placement_is_an_error():
    numpy = pytest.importorskip("numpy")
    with pytest.raises(ValueError, match="is not a placement"):
        placement_position(numpy.array([0.0, 0.0, 10.0]), ARM)


@pytest.mark.parametrize(
    ("placement", "key", "suggestion"),
    [
        ({"pos": [0, 0, 10]}, "pos", "position"),
        ({"translation": [0, 0, 10]}, "translation", "position"),
        ({"positon": [0, 0, 10]}, "positon", "position"),
        ({"position": [0, 0, 10], "rotation": [0, 0, 90]}, "rotation", "orientation"),
        ({"position": [0, 0, 10], "orientaton": [0, 0, 90]}, "orientaton", "orientation"),
    ],
)
def test_an_unknown_mapping_key_is_named_with_a_suggestion(placement, key, suggestion):
    with pytest.raises(ValueError) as info:
        placement_position(placement, ARM)
    message = str(info.value)
    assert message.startswith(ARM)
    assert f"unknown key {key!r} (did you mean {suggestion!r}?)" in message


def test_an_unknown_key_without_a_near_match_has_no_suggestion():
    with pytest.raises(ValueError) as info:
        placement_position({"position": [0, 0, 10], "colour": "red"}, ARM)
    message = str(info.value)
    assert "unknown key 'colour';" in message
    assert "did you mean" not in message


def test_a_mapping_without_position_is_an_error():
    with pytest.raises(ValueError) as info:
        placement_position({"orientation": [0, 0, 90]}, ARM)
    assert str(info.value).startswith(f"{ARM} {{'orientation': [0, 0, 90]}} has no 'position'")


def test_the_accepted_forms_still_give_the_position():
    assert placement_position(None, ARM) is None
    assert placement_position([1, 2, 3], ARM) == [1.0, 2.0, 3.0]
    assert placement_position((1, 2, 3), ARM) == [1.0, 2.0, 3.0]
    assert placement_position({"position": [1, 2, 3]}, ARM) == [1.0, 2.0, 3.0]
    assert placement_position({"position": [1, 2, 3], "orientation": [0, 0, 9]}, ARM) == [1.0, 2.0, 3.0]
    assert placement_position(_LocationLike([1, 2, 3]), ARM) == [1.0, 2.0, 3.0]


# --- placed_object: applying the placement -----------------------------------


def _entry(obj, placement):
    return {"label": "arm", "object": obj, "placement": placement}


def test_a_located_failure_is_an_error_naming_the_part_and_the_cause():
    cause = TypeError("incompatible function arguments")
    shape = _Shape(fail=cause)
    with pytest.raises(ValueError) as info:
        placed_object(_entry(shape, _LocationLike([0, 0, 10])))
    message = str(info.value)
    assert message.startswith(ARM)
    assert "could not be applied to the _Shape (TypeError: incompatible function arguments)" in message
    assert info.value.__cause__ is cause


def test_a_valid_placement_is_applied_with_located():
    location = _LocationLike([0, 0, 10])
    shape = _Shape()
    assert placed_object(_entry(shape, location)) == ("placed", location)
    assert shape.calls == [location]


def test_no_placement_and_dict_geometry_are_returned_unchanged():
    shape = _Shape()
    assert placed_object(_entry(shape, None)) is shape
    block = {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}}
    assert placed_object(_entry(block, [0, 0, 10])) is block
    assert shape.calls == []


def test_an_empty_shape_is_returned_unchanged_without_calling_located():
    # build123d raises "Cannot locate an empty shape"; an empty shape is the
    # same at every position, so returning it is correct.
    shape = _Shape(fail=ValueError("Cannot locate an empty shape"), is_null=True)
    assert placed_object(_entry(shape, _LocationLike([0, 0, 10]))) is shape
    assert shape.calls == []


@pytest.mark.parametrize("placement", [[0, 0, 10], (0, 0, 10), {"position": [0, 0, 10]}])
def test_a_sequence_or_mapping_cannot_place_a_shape(placement):
    shape = _Shape()
    with pytest.raises(ValueError) as info:
        placed_object(_entry(shape, placement))
    message = str(info.value)
    assert message.startswith(f"{ARM} {placement!r} cannot place a _Shape")
    assert "Pos(x, y, z)" in message
    assert shape.calls == []


def test_an_unrecognised_placement_on_a_shape_gets_the_accepted_forms_message():
    shape = _Shape()
    with pytest.raises(ValueError, match=r"^object 'arm' placement 5 is not a placement"):
        placed_object(_entry(shape, 5))
    assert shape.calls == []


def test_an_object_without_located_cannot_be_placed():
    class Builder:
        pass

    with pytest.raises(ValueError) as info:
        placed_object(_entry(Builder(), _LocationLike([0, 0, 10])))
    message = str(info.value)
    assert message.startswith(ARM)
    assert "Builder has no located() method" in message


# --- cadx run ----------------------------------------------------------------


def _run_cadx(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


def _run_design(tmp_path: Path, body: str):
    (tmp_path / "design.py").write_text(body, encoding="utf-8")
    result = _run_cadx(tmp_path, "run", str(tmp_path / "design.py"))
    payload = json.loads(result.stdout)
    run_dir = tmp_path / payload["artifact_dir"]
    diagnostics = json.loads((run_dir / "diagnostics.json").read_text(encoding="utf-8"))
    return result, payload, diagnostics


_BLOCK = '{"bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}}'


@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        ("5", f"{ARM} 5 is not a placement"),
        ('"up"', f"{ARM} 'up' is not a placement"),
        ('{"pos": [0, 0, 10]}', "unknown key 'pos' (did you mean 'position'?)"),
        ('{"orientation": [0, 0, 0]}', "has no 'position'"),
        ('{"position": [0, 0, 10], "rotation": [0, 0, 90]}', "unknown key 'rotation' (did you mean 'orientation'?)"),
    ],
    ids=["int", "string", "pos", "no-position", "rotation"],
)
def test_run_of_dict_geometry_fails_on_an_unrecognised_placement(tmp_path, placement, expected):
    result, payload, diagnostics = _run_design(
        tmp_path, f'from cadx import publish\n\n\ndef build(params):\n    publish("arm", {_BLOCK}, placement={placement})\n'
    )

    assert result.returncode == 1
    assert payload["status"] == "error"
    (error,) = diagnostics["errors"]
    assert error["type"] == "ValueError"
    assert error["message"].startswith(ARM)
    assert expected in error["message"]
    assert result.stderr == ""


def test_an_unrecognised_mate_frame_is_a_mate_failed_warning_naming_the_frame(tmp_path):
    result, payload, diagnostics = _run_design(
        tmp_path,
        "from cadx import mate, publish\n\n\ndef build(params):\n"
        f'    publish("base", {_BLOCK})\n'
        f'    publish("arm", {_BLOCK}, mate=mate(to="base", anchor=5, target=[0, 0, 10]))\n',
    )

    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["label"] == "arm"
    assert warning["message"].startswith("mate of 'arm' anchor 5 is not a placement")
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert "placement" not in arm


# --- real build123d parts ----------------------------------------------------


@pytest.mark.kernel
@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        ("5", f"{ARM} 5 is not a placement"),
        ("[0, 0, 10]", f"{ARM} [0, 0, 10] cannot place a Box"),
        ("Axis.Z", "could not be applied to the Box (TypeError"),
    ],
    ids=["int", "list", "axis-located-fails"],
)
def test_run_of_a_real_part_fails_on_a_placement_it_cannot_apply(tmp_path, placement, expected):
    result, payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Axis, Box\nfrom cadx import publish\n\n\ndef build(params):\n"
        f'    publish("arm", Box(10, 10, 10), placement={placement})\n',
    )

    assert result.returncode == 1
    assert payload["status"] == "error"
    (error,) = diagnostics["errors"]
    assert error["type"] == "ValueError"
    assert error["message"].startswith(ARM)
    assert expected in error["message"]


@pytest.mark.kernel
def test_an_empty_real_part_with_a_placement_still_runs(tmp_path):
    result, payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Location, Part\nfrom cadx import publish\n\n\ndef build(params):\n"
        '    publish("empty", Part(), placement=Location((0, 0, 5)))\n',
    )

    assert result.returncode == 0, result.stderr
    (empty,) = diagnostics["published"]
    assert empty["placement"]["position"] == [0.0, 0.0, 5.0]
    assert empty["bbox"]["size"] == [0.0, 0.0, 0.0]
