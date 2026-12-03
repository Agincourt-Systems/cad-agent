"""ADR 0085: dict geometry is translated only, so a rotation on it fails.

Before ADR 0085 a dict publication given a placement orientation recorded
the rotation in ``spatial.json`` and translated its bounding box only, and a
synthetic mate dropped the rotation of its frames. The kernel-free tests run
``cadx run`` on dict designs and call ``normalize_published`` with a
``Location`` stand-in; the kernel tests use real build123d ``Location``s.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.normalize import normalize_published
from cadx import placement as placement_module

REPO_ROOT = Path(__file__).resolve().parents[1]
ARM = "object 'arm' placement"
TRANSLATED_ONLY = "dict geometry is translated only (ADR 0085)"


class _LocationLike:
    """A build123d ``Location`` stand-in: ``position`` and ``orientation``."""

    def __init__(self, position, orientation):
        self.position = position
        self.orientation = orientation


def _run_design(tmp_path: Path, body: str):
    (tmp_path / "design.py").write_text(body, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", str(tmp_path / "design.py")],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )
    payload = json.loads(result.stdout)
    run_dir = tmp_path / payload["artifact_dir"]
    diagnostics = json.loads((run_dir / "diagnostics.json").read_text(encoding="utf-8"))
    return result, payload, diagnostics


_MASS = '{"volume": 1600.0, "center_of_mass": [20, 5, 2], "matrix_of_inertia": [[1, 0, 0], [0, 2, 0], [0, 0, 3]]}'
_ARM = f'{{"bbox": {{"min": [0, 0, 0], "max": [40, 10, 4]}}, "mass_properties": {_MASS}, "topology": {{"solids": 1}}}}'
_BLOCK = '{"bbox": {"min": [0, 0, 0], "max": [5, 5, 5]}}'


def _publish_arm(placement: str) -> str:
    return f'from cadx import publish\n\n\ndef build(params):\n    publish("arm", {_ARM}, placement={placement})\n'


# --- translation_only --------------------------------------------------------


@pytest.mark.parametrize(
    "orientation",
    [[0, 0, 90], [90, 0, 0], [0, -45, 0], [0, 0, 2e-9]],
    ids=["z90", "x90", "y-45", "just-above-threshold"],
)
def test_a_rotation_is_an_error_naming_the_field(orientation):
    with pytest.raises(ValueError) as info:
        placement_module.translation_only({"position": [1, 2, 3], "orientation": orientation}, ARM)
    message = str(info.value)
    assert message.startswith(f"{ARM} orientation {[float(v) for v in orientation]!r} cannot be applied")
    assert TRANSLATED_ONLY in message
    assert "publish a build123d shape" in message


@pytest.mark.parametrize(
    "placement",
    [
        [1, 2, 3],
        (1, 2, 3),
        {"position": [1, 2, 3]},
        {"position": [1, 2, 3], "orientation": [0, 0, 0]},
        {"position": [1, 2, 3], "orientation": [-0.0, 0.0, -0.0]},
        {"position": [1, 2, 3], "orientation": [1e-9, -1e-9, 0]},
        _LocationLike([1, 2, 3], [-0.0, 0.0, -0.0]),
    ],
    ids=["list", "tuple", "mapping", "zero", "signed-zero", "at-threshold", "location-identity"],
)
def test_an_unrotated_placement_gives_its_position(placement):
    assert placement_module.translation_only(placement, ARM) == [1.0, 2.0, 3.0]


def test_no_placement_gives_none():
    assert placement_module.translation_only(None, ARM) is None


def test_a_bad_position_is_reported_before_the_orientation():
    with pytest.raises(ValueError, match=r"^object 'arm' placement position"):
        placement_module.translation_only({"position": [1, 2], "orientation": [0, 0, 90]}, ARM)


def test_a_rotated_location_is_an_error():
    with pytest.raises(ValueError, match=r"^object 'arm' placement orientation \[0\.0, 0\.0, 30\.0\] cannot be applied"):
        placement_module.translation_only(_LocationLike([1, 2, 3], (0.0, 0.0, 30.0)), ARM)


# --- normalize_published -----------------------------------------------------


def test_normalize_rejects_a_rotated_location_on_dict_geometry():
    entry = {
        "label": "arm",
        "object": {"bbox": {"min": [0, 0, 0], "max": [40, 10, 4]}},
        "placement": _LocationLike([100, 0, 0], (0.0, 0.0, 90.0)),
    }
    with pytest.raises(ValueError, match=r"^object 'arm' placement orientation"):
        normalize_published(entry)


def test_normalize_translates_dict_geometry_under_an_identity_location():
    entry = {
        "label": "arm",
        "object": {"bbox": {"min": [0, 0, 0], "max": [40, 10, 4]}},
        "placement": _LocationLike([100, 0, 0], (-0.0, 0.0, -0.0)),
    }
    record = normalize_published(entry)
    assert record["bbox"] == {"min": [100.0, 0.0, 0.0], "max": [140.0, 10.0, 4.0], "size": [40.0, 10.0, 4.0]}
    assert record["placement"] == {"position": [100.0, 0.0, 0.0], "orientation": [-0.0, 0.0, -0.0]}


# --- cadx run: placement -----------------------------------------------------


@pytest.mark.parametrize(
    "orientation",
    ["[0, 0, 90]", "[0, 1e-06, 0]", "[-30, 0, 0]"],
    ids=["z90", "tiny-y", "x-30"],
)
def test_run_of_dict_geometry_with_a_rotation_fails(tmp_path, orientation):
    result, payload, diagnostics = _run_design(
        tmp_path, _publish_arm(f'{{"position": [100, 0, 0], "orientation": {orientation}}}')
    )

    assert result.returncode == 1
    assert payload["status"] == "error"
    (error,) = diagnostics["errors"]
    assert error["type"] == "ValueError"
    assert error["message"].startswith(f"{ARM} orientation")
    assert TRANSLATED_ONLY in error["message"]
    assert result.stderr == ""


# The record of a zero-orientation dict placement: the bounding box and,
# since ADR 0087, the center of mass move; the other mass properties and the
# topology are copied.
_ZERO_RECORD = {
    "bbox": {"max": [140.0, 10.0, 4.0], "min": [100.0, 0.0, 0.0], "size": [40.0, 10.0, 4.0]},
    "bbox_local": {"max": [40, 10, 4], "min": [0, 0, 0], "size": [40, 10, 4]},
    "id": "obj.arm",
    "label": "arm",
    "mass_properties": {
        "center_of_mass": [120.0, 5.0, 2.0],
        "matrix_of_inertia": [[1, 0, 0], [0, 2, 0], [0, 0, 3]],
        "volume": 1600.0,
    },
    "role": "part",
    "topology": {"solids": 1},
}


@pytest.mark.parametrize(
    ("placement", "orientation"),
    [
        ('{"position": [100, 0, 0], "orientation": [0, 0, 0]}', [0.0, 0.0, 0.0]),
        ('{"position": [100, 0, 0], "orientation": [-0.0, 0.0, -0.0]}', [-0.0, 0.0, -0.0]),
        ('{"position": [100, 0, 0], "orientation": [0, 0, 1e-10]}', [0.0, 0.0, 1e-10]),
        ('{"position": [100, 0, 0]}', [0.0, 0.0, 0.0]),
        ("[100, 0, 0]", [0.0, 0.0, 0.0]),
    ],
    ids=["zero", "signed-zero", "residue", "no-orientation", "list"],
)
def test_run_of_dict_geometry_without_a_rotation_moves_only_the_box_and_the_center_of_mass(tmp_path, placement, orientation):
    result, _payload, diagnostics = _run_design(tmp_path, _publish_arm(placement))

    assert result.returncode == 0, result.stderr
    (arm,) = diagnostics["published"]
    assert arm == {**_ZERO_RECORD, "placement": {"position": [100.0, 0.0, 0.0], "orientation": orientation}}
    # Signed zeros survive into the record exactly, as before.
    assert [str(value) for value in arm["placement"]["orientation"]] == [str(value) for value in orientation]


# --- cadx run: synthetic mates -----------------------------------------------


def _mated_arm(anchor: str, target: str, kind: str = "") -> str:
    return (
        "from cadx import mate, publish\n\n\ndef build(params):\n"
        f'    publish("base", {_BLOCK}, placement=[0, 0, 10])\n'
        f'    publish("arm", {_BLOCK}, mate=mate(to="base", {kind}anchor={anchor}, target={target}))\n'
    )


@pytest.mark.parametrize(
    ("anchor", "target", "frame"),
    [
        ('{"position": [0, 0, 0], "orientation": [0, 0, 90]}', "[1, 2, 3]", "mate of 'arm' anchor orientation"),
        ("[0, 0, 0]", '{"position": [1, 2, 3], "orientation": [0, 90, 0]}', "mate of 'arm' target orientation"),
    ],
    ids=["anchor", "target"],
)
def test_a_rotated_frame_on_a_dict_mate_is_a_mate_failed_warning(tmp_path, anchor, target, frame):
    result, _payload, diagnostics = _run_design(tmp_path, _mated_arm(anchor, target))

    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["label"] == "arm"
    assert warning["message"].startswith(frame)
    assert TRANSLATED_ONLY in warning["message"]
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert "placement" not in arm


def test_a_prismatic_dict_mate_with_unrotated_frames_is_placed_as_before(tmp_path):
    result, _payload, diagnostics = _run_design(
        tmp_path,
        _mated_arm('{"position": [0, 0, 0], "orientation": [0, 0, 0]}', "(1, 2, 3)", kind='kind="prismatic", travel=3, '),
    )

    assert result.returncode == 0, result.stderr
    assert diagnostics["warnings"] == []
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert arm["placement"] == {"position": [1.0, 2.0, 16.0], "orientation": [0.0, 0.0, 0.0]}
    assert arm["bbox"]["min"] == [1.0, 2.0, 16.0]


# --- real build123d Locations ------------------------------------------------


@pytest.mark.kernel
def test_run_of_dict_geometry_with_a_rotated_location_fails(tmp_path):
    result, payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Location\nfrom cadx import publish\n\n\ndef build(params):\n"
        f'    publish("arm", {_BLOCK}, placement=Location((100, 0, 0), (0, 0, 90)))\n',
    )

    assert result.returncode == 1
    assert payload["status"] == "error"
    (error,) = diagnostics["errors"]
    assert error["message"].startswith(f"{ARM} orientation")
    assert TRANSLATED_ONLY in error["message"]


@pytest.mark.kernel
def test_run_of_dict_geometry_with_unrotated_locations_is_translated(tmp_path):
    # build123d spells an unrotated Location's orientation with signed zeros,
    # and a composed identity leaves rounding residue; both are accepted.
    result, _payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Location, Pos, Rot\nfrom cadx import publish\n\n\ndef build(params):\n"
        f'    publish("a", {_BLOCK}, placement=Location((5, 0, 0)))\n'
        f'    publish("b", {_BLOCK}, placement=Pos(1, 2, 3))\n'
        f'    publish("c", {_BLOCK}, placement=Pos(7, 0, 0) * Rot(10, 20, 30) * Rot(10, 20, 30).inverse())\n',
    )

    assert result.returncode == 0, result.stderr
    objects = {obj["label"]: obj for obj in diagnostics["published"]}
    assert objects["a"]["bbox"]["min"] == [5.0, 0.0, 0.0]
    assert objects["b"]["bbox"]["min"] == [1.0, 2.0, 3.0]
    assert objects["c"]["bbox"]["min"] == pytest.approx([7.0, 0.0, 0.0], abs=1e-9)


@pytest.mark.kernel
def test_a_dict_child_of_a_rotated_real_parent_is_a_mate_failed_warning(tmp_path):
    result, _payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Box, Location\nfrom cadx import mate, publish\n\n\ndef build(params):\n"
        '    publish("base", Box(40, 30, 6), placement=Location((0, 0, 3), (0, 0, 30)))\n'
        f'    publish("arm", {_BLOCK}, mate=mate(to="base", anchor=Location((0, 0, 0)), target=Location((10, 0, 3))))\n',
    )

    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["label"] == "arm"
    assert warning["message"].startswith("mate of 'arm' parent 'base' placement orientation")
    arm = next(obj for obj in diagnostics["published"] if obj["label"] == "arm")
    assert "placement" not in arm


@pytest.mark.kernel
def test_a_dict_child_with_a_rotated_location_target_is_a_mate_failed_warning(tmp_path):
    result, _payload, diagnostics = _run_design(
        tmp_path,
        "from build123d import Location\nfrom cadx import mate, publish\n\n\ndef build(params):\n"
        f'    publish("base", {_BLOCK})\n'
        f'    publish("arm", {_BLOCK}, mate=mate(to="base", anchor=Location((0, 0, 0)), '
        "target=Location((10, 0, 3), (0, 90, 0))))\n",
    )

    assert result.returncode == 0, result.stderr
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "mate_failed"]
    assert warning["message"].startswith("mate of 'arm' target orientation")
