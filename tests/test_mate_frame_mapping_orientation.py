"""ADR 0088: a mapping mate frame's orientation is applied to a real shape.

``{"position": p, "orientation": o}`` as an ``anchor`` or ``target`` was
applied to a real shape as a translation while ``spatial.json`` recorded the
orientation. It now means ``Location(p, o)``. The frames are composed with
build123d, so every test here needs the kernel.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.kernel
pytest.importorskip("build123d")

from build123d import Align, Box, Location  # noqa: E402

from cadx.normalize import normalize_published  # noqa: E402
from cadx.placement import resolve_mates  # noqa: E402
from cadx.registry import mate  # noqa: E402


def _assemble(child_mate, child=None):
    """Resolve one mate of an arm onto a base placed at ``[0, 0, 5]``."""

    base = {"label": "base", "object": Box(40, 40, 10), "placement": Location((0, 0, 5))}
    arm_shape = child if child is not None else Box(30, 6, 4, align=(Align.MIN, Align.CENTER, Align.MIN))
    arm = {"label": "arm", "object": arm_shape, "mate": child_mate}
    warnings = resolve_mates([base, arm])
    return (normalize_published(arm) if "placement" in arm else None), warnings


def _same(record, expected):
    """The placement, box, and mate export of two records agree to 1e-9."""

    def close(left, right):
        if isinstance(left, dict):
            return left.keys() == right.keys() and all(close(left[key], right[key]) for key in left)
        if isinstance(left, list):
            return len(left) == len(right) and all(close(a, b) for a, b in zip(left, right, strict=True))
        if isinstance(left, float) or isinstance(right, float):
            return left == pytest.approx(right, abs=1e-9)
        return left == right

    for key in ("placement", "bbox", "mate"):
        assert close(record[key], expected[key]), (key, record[key], expected[key])


@pytest.mark.parametrize(
    ("frame", "orientation"),
    [("target", (0, 0, 90)), ("anchor", (0, 0, 90)), ("target", (90, 0, 0)), ("anchor", (10, -20, 30)), ("target", (10, -20, 30))],
    ids=["target-z90", "anchor-z90", "target-x90", "anchor-xyz", "target-xyz"],
)
def test_a_mapping_frame_with_an_orientation_places_the_part_as_the_same_location_does(frame, orientation):
    position = (10, 0, 5)
    other = "anchor" if frame == "target" else "target"
    mapping = {frame: {"position": list(position), "orientation": list(orientation)}, other: [0, 0, 0]}
    location = {frame: Location(position, orientation), other: [0, 0, 0]}

    record, warnings = _assemble(mate(to="base", **mapping))
    expected, _ = _assemble(mate(to="base", **location))

    assert warnings == []
    _same(record, expected)
    # The recorded frame states the rotation that was applied.
    assert record["mate"][frame]["orientation"] == pytest.approx(list(orientation), abs=1e-9)
    assert record["bbox"]["size"] != pytest.approx([30.0, 6.0, 4.0], abs=1e-6)


def test_a_rotated_mapping_target_turns_the_arm():
    """Hand-checked: a 30 x 6 x 4 arm along +X, turned 90 degrees about Z at
    the top of the base, runs along +Y."""

    target = {"position": [10, 0, 5], "orientation": [0, 0, 90]}

    record, _ = _assemble(mate(to="base", anchor=[0, 0, 0], target=target))

    assert record["bbox"]["min"] == pytest.approx([7.0, 0.0, 10.0], abs=1e-6)
    assert record["bbox"]["max"] == pytest.approx([13.0, 30.0, 14.0], abs=1e-6)
    assert record["placement"]["orientation"] == pytest.approx([0.0, 0.0, 90.0], abs=1e-9)


def test_a_revolute_mate_about_a_rotated_mapping_target_exports_the_rotated_axis():
    target = {"position": [10, 0, 5], "orientation": [90, 0, 0]}
    spec = {"to": "base", "anchor": [0, 0, 0], "kind": "revolute", "angle": 30.0}

    record, warnings = _assemble(mate(target=target, **spec))
    expected, _ = _assemble(mate(target=Location((10, 0, 5), (90, 0, 0)), **spec))

    assert warnings == []
    _same(record, expected)
    # The joint axis is the target frame's local Z, which X+90 turns to -Y.
    assert record["mate"]["axis"] == pytest.approx([0.0, -1.0, 0.0], abs=1e-9)


@pytest.mark.parametrize(
    "target",
    [{"position": [10, 0, 5]}, {"position": [10, 0, 5], "orientation": [0, 0, 0]}, [10, 0, 5], (10, 0, 5)],
    ids=["no-orientation", "zero-orientation", "list", "tuple"],
)
def test_a_frame_without_a_rotation_is_applied_as_a_position(target):
    record, warnings = _assemble(mate(to="base", anchor=[0, 0, 0], target=target))
    expected, _ = _assemble(mate(to="base", anchor=[0, 0, 0], target=Location((10, 0, 5))))

    assert warnings == []
    _same({**record, "mate": None}, {**expected, "mate": None})
    assert record["bbox"]["size"] == pytest.approx([30.0, 6.0, 4.0], abs=1e-9)


def test_a_rotated_mapping_frame_on_a_dict_child_still_fails_the_mate():
    target = {"position": [10, 0, 5], "orientation": [0, 0, 90]}

    record, warnings = _assemble(
        mate(to="base", anchor=[0, 0, 0], target=target), child={"bbox": {"min": [0, 0, 0], "max": [30, 6, 4]}}
    )

    assert record is None
    [warning] = warnings
    assert warning["type"] == "mate_failed"
    assert warning["message"].startswith("mate of 'arm' target orientation")


def test_a_malformed_mapping_orientation_fails_the_mate_naming_the_frame():
    target = {"position": [10, 0, 5], "orientation": [0, 90]}

    record, warnings = _assemble(mate(to="base", anchor=[0, 0, 0], target=target))

    assert record is None
    [warning] = warnings
    assert warning["type"] == "mate_failed"
    assert warning["message"].startswith("mate of 'arm' target orientation")
