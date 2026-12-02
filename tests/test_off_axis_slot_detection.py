"""An obround slot is detected in any pose, with the same size.

A rigid placement changes where features are, not what they are (see
``tests/test_tilted_feature_detection.py``). Slot detection paired the two
half-cylinder ends along a principal axis and measured the length along it,
so a plate turned 35 degrees about its own normal reported no slot (LOG.md,
2026-12-01, item D15). A tilt about the slot's length axis already worked.
"""

from __future__ import annotations

from math import sqrt
from typing import Any

import pytest

pytestmark = pytest.mark.kernel
build123d = pytest.importorskip("build123d")

from build123d import (  # noqa: E402
    BuildPart,
    BuildSketch,
    Location,
    Locations,
    Mode,
    Plane,
    Rectangle,
    SlotOverall,
    extrude,
)

from cadx.inspector import _detected_topology_features  # noqa: E402
from cadx.sheetmetal import bend_chain  # noqa: E402

PLACEMENTS = [
    pytest.param(Location((0, 0, 0), (0, 0, 35)), id="about-normal-35"),
    pytest.param(Location((0, 0, 0), (0, 0, 45)), id="about-normal-45"),
    pytest.param(Location((12, -7, 3), (20, 35, 50)), id="compound"),
]


def _slotted_plate(slots: list[tuple[float, float, float]]) -> Any:
    """80 x 60 x 4 plate with 22 x 6 obround through slots, each given as
    (x, y, angle of its length from X in degrees)."""

    with BuildPart() as plate:
        with BuildSketch():
            Rectangle(80, 60)
            for x, y, angle in slots:
                with Locations(Location((x, y, 0), (0, 0, angle))):
                    SlotOverall(22, 6, mode=Mode.SUBTRACT)
        extrude(amount=4)
    return plate.part


def _slots(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [feature for feature in features if feature["kind"] == "slot"]


def _moved(placement: Location, point: list[float]) -> list[float]:
    return list((placement * Location(tuple(point))).position)


def _turned(placement: Location, direction: list[float]) -> list[float]:
    return [a - b for a, b in zip(_moved(placement, direction), _moved(placement, [0.0, 0.0, 0.0]), strict=True)]


def _distance(left: list[float], right: list[float]) -> float:
    return sqrt(sum((a - b) ** 2 for a, b in zip(left, right, strict=True)))


def _assert_follows(flat: list[dict[str, Any]], placed: list[dict[str, Any]], placement: Location) -> None:
    """Each placed slot is a flat slot moved by the placement: same width and
    length, center moved, elongation axis turned (sense included)."""

    assert len(placed) == len(flat)
    for reference in flat:
        center = _moved(placement, reference["center"])
        [match] = [slot for slot in placed if _distance(slot["center"], center) < 1e-6]
        assert match["width"] == pytest.approx(reference["width"], abs=1e-6)
        assert match["length"] == pytest.approx(reference["length"], abs=1e-6)
        assert _distance(match["axis"], _turned(placement, reference["axis"])) < 1e-6
        assert match["through"] is True


def test_axis_aligned_slot_records_are_unchanged():
    [along_x] = _slots(_detected_topology_features(_slotted_plate([(0, 0, 0)]), "p"))
    [along_y] = _slots(_detected_topology_features(_slotted_plate([(0, 0, 90)]), "p"))
    common = {"kind": "slot", "source_object": "obj.p", "width": 6.0, "length": 22.0, "through": True, "detected": True}
    assert along_x == {**common, "id": "feat.auto_p_slot_1", "center": [0.0, 0.0, 2.0], "axis": [-1.0, 0.0, 0.0]}
    assert along_y == {**common, "id": "feat.auto_p_slot_1", "center": [0.0, 0.0, 2.0], "axis": [0.0, -1.0, 0.0]}


@pytest.mark.parametrize("placement", PLACEMENTS)
def test_one_slot_in_any_pose(placement):
    plate = _slotted_plate([(0, 0, 0)])
    flat = _slots(_detected_topology_features(plate, "p"))
    placed = _slots(_detected_topology_features(plate.located(placement), "p"))
    _assert_follows(flat, placed, placement)


@pytest.mark.parametrize("placement", PLACEMENTS)
@pytest.mark.parametrize(
    "layout",
    [[(0, -12, 0), (0, 12, 0)], [(-20, 0, 0), (20, 0, 90)], [(-15, 0, 30), (15, 0, 30)]],
    ids=["parallel", "perpendicular", "parallel-off-axis"],
)
def test_ends_of_different_slots_are_not_paired(layout, placement):
    """Ends of two slots also lie on parallel axes at the slot radius; only
    the two ends of one slot open toward each other."""

    plate = _slotted_plate(layout)
    flat = _slots(_detected_topology_features(plate, "p"))
    assert len(flat) == 2
    assert all(slot["length"] == pytest.approx(22.0, abs=1e-6) for slot in flat)
    _assert_follows(flat, _slots(_detected_topology_features(plate.located(placement), "p")), placement)


def _bend(radius: float) -> dict:
    return {"angle_deg": 90, "inside_radius": radius, "k_factor": 0.4}


def _slotted_channel(radius: float) -> Any:
    """A U-channel (t 2, 30 wide) with a 22 x 6 slot through its base flange."""

    part = bend_chain([30, 40, 30], [_bend(radius), _bend(radius)], thickness=2.0, width=30.0)
    with BuildPart() as cutter:
        with BuildSketch(Plane.XY.offset(-4)):
            with Locations((15, -15)):
                SlotOverall(22, 6)
        extrude(amount=10)
    return part.folded - cutter.part


@pytest.mark.parametrize("placement", PLACEMENTS)
@pytest.mark.parametrize("radius", [3.0, 0.0], ids=["bend-radius-3", "sharp-bends"])
def test_slot_in_a_bent_part_in_any_pose(radius, placement):
    """The bend arcs stay out of slot pairing in a turned part: concentric
    inside and outside arcs (radius 3), or lone convex outside arcs (sharp
    bends)."""

    channel = _slotted_channel(radius)
    flat = _slots(_detected_topology_features(channel, "m", [radius, radius]))
    assert len(flat) == 1
    assert flat[0]["length"] == pytest.approx(22.0, abs=1e-6)
    placed = _slots(_detected_topology_features(channel.located(placement), "m", [radius, radius]))
    _assert_follows(flat, placed, placement)


def _rounded_plate() -> Any:
    """80 x 60 x 4 plate with its four corners rounded to radius 3, and one
    22 x 6 slot whose ends have the same radius."""

    from build123d import Axis, fillet

    plate = _slotted_plate([(0, 0, 0)])
    corners = plate.edges().filter_by(Axis.Z).filter_by(lambda edge: abs(edge.center().X) > 39)
    return fillet(corners, 3.0)


@pytest.mark.parametrize("placement", [Location(), *PLACEMENTS[:1], *PLACEMENTS[2:]])
def test_rounded_corners_are_not_slot_ends(placement):
    """Two rounded corners are partial cylinders of one radius on parallel
    axes that bulge apart, but they are convex: a slot end is surrounded by
    material. They used to pair as two 57 mm phantom slots."""

    slots = _slots(_detected_topology_features(_rounded_plate().located(placement), "p"))
    assert len(slots) == 1
    assert slots[0]["width"] == pytest.approx(6.0, abs=1e-6)
    assert slots[0]["length"] == pytest.approx(22.0, abs=1e-6)


@pytest.mark.parametrize("placement", [Location(), *PLACEMENTS[:1], *PLACEMENTS[2:]])
def test_hole_split_by_a_slit_is_not_a_slot(placement):
    """A 10 mm hole crossed by a 2 mm slit leaves two arcs of one radius on
    one axis line; they used to pair as a 10 x 10 phantom slot."""

    from build123d import Box, Cylinder

    split = Box(40, 40, 4) - Cylinder(5, 4) - Box(2, 60, 4)
    assert _slots(_detected_topology_features(split.located(placement), "p")) == []
