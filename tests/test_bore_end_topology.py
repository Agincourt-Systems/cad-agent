"""Hole ends are decided by the faces that meet them, with the same answers
the probes give.

A hole is ``through`` when both ends of its cylinder are open (ADR 0066).
The probes that decide an end each cost a solid-classifier call that grows
with the part's face count; a plate of 100 countersunk holes took ten times
as long as one of plain holes (LOG.md, 2026-12-01, item 13). The face across
the end circle fixes the answer without the classifier, and the classifier
remains for ends the faces do not decide. These tests pin the detected
``through``, ``depth``, and ``countersink_of`` values, and check that the
faces and the probes agree wherever the faces decide.
"""

from __future__ import annotations

from math import radians, tan
from typing import Any

import pytest

pytestmark = pytest.mark.kernel
build123d = pytest.importorskip("build123d")

from build123d import (  # noqa: E402
    Box,
    BuildPart,
    Compound,
    Cone,
    CounterBoreHole,
    CounterSinkHole,
    Cylinder,
    Hole,
    Location,
    Locations,
    Pos,
    Rot,
)

from cadx.inspector import _detected_topology_features, _end_is_open, _end_topology, _MaterialTest  # noqa: E402

TILT = Location((3, -2, 1), (17, 29, 41))
POSES = pytest.mark.parametrize("placement", [Location(), TILT], ids=["axis_aligned", "tilted"])

# CounterSinkHole's default 82 degree countersink from radius 3 to 5 is
# (5 - 3) / tan(41 degrees) deep.
SINK_DEPTH = 2 / tan(radians(41))


def _plate(make_hole) -> Any:
    """30 x 30 x 10 plate with one hole drilled from the top face."""

    with BuildPart() as plate:
        Box(30, 30, 10)
        with Locations((0, 0, 5)):
            make_hole()
    return plate.part


HOLES = {
    "through": lambda: Hole(radius=3),
    "blind": lambda: Hole(radius=3, depth=6),
    "counterbored_through": lambda: CounterBoreHole(radius=3, counter_bore_radius=5, counter_bore_depth=3),
    "counterbored_blind": lambda: CounterBoreHole(radius=3, counter_bore_radius=5, counter_bore_depth=3, depth=7),
    "countersunk_through": lambda: CounterSinkHole(radius=3, counter_sink_radius=5),
    "countersunk_blind": lambda: CounterSinkHole(radius=3, counter_sink_radius=5, depth=7),
}

# Per hole: each detected cylindrical or conical hole as (kind, diameter,
# through, depth, countersinks the bore). A counterbore's narrow bore opens
# into the counterbore, so it is through when the hole is; the counterbore
# ends on its shoulder. A countersink's bore opens into the cone.
EXPECTED = {
    "through": [("cylindrical_hole", 6.0, True, None, None)],
    "blind": [("cylindrical_hole", 6.0, False, 6.0, None)],
    "counterbored_through": [
        ("cylindrical_hole", 6.0, True, None, None),
        ("cylindrical_hole", 10.0, False, 3.0, None),
    ],
    "counterbored_blind": [
        ("cylindrical_hole", 6.0, False, 4.0, None),
        ("cylindrical_hole", 10.0, False, 3.0, None),
    ],
    "countersunk_through": [
        ("conical_hole", 6.0, None, SINK_DEPTH, True),
        ("cylindrical_hole", 6.0, True, None, None),
    ],
    "countersunk_blind": [
        ("conical_hole", 6.0, None, SINK_DEPTH, True),
        ("cylindrical_hole", 6.0, False, 7.0 - SINK_DEPTH, None),
    ],
}


def _holes(features: list[dict[str, Any]]) -> list[tuple]:
    bores = {feature["id"] for feature in features if feature["kind"] == "cylindrical_hole"}
    return sorted(
        (
            feature["kind"],
            round(feature.get("diameter", feature.get("diameter_minor", 0.0)), 4),
            feature.get("through"),
            None if "depth" not in feature else round(feature["depth"], 4),
            (feature["countersink_of"] in bores) if "countersink_of" in feature else None,
        )
        for feature in features
        if feature["kind"] in {"cylindrical_hole", "conical_hole"}
    )


def _rounded(rows: list[tuple]) -> list[tuple]:
    return sorted(tuple(round(value, 4) if isinstance(value, float) else value for value in row) for row in rows)


@POSES
@pytest.mark.parametrize("hole", sorted(HOLES))
def test_through_depth_and_countersink_are_pinned(hole, placement):
    part = _plate(HOLES[hole]).located(placement)
    assert _holes(_detected_topology_features(part, "plate")) == _rounded(EXPECTED[hole])


def _bore_ends(shape: Any) -> list[tuple[Any, list[float], list[float], float, float]]:
    """(face, mid-depth axis point, axis, end offset, radius) for both ends
    of every concave full cylinder of an axis-aligned ``shape``."""

    from cadx.inspector import _cylinder_of, _is_convex

    ends = []
    for face in shape.faces():
        measured = _cylinder_of(face) if face.geom_type.name == "CYLINDER" else None
        if measured is None or _is_convex(face, measured[1], measured[0]):
            continue
        position, axis, radius = measured
        box = face.bounding_box()
        index = max(range(3), key=lambda i: abs(axis[i]))
        extent = tuple(box.size)[index]
        center = list(box.center())
        ends.extend((face, center, axis, sense * extent / 2, radius) for sense in (1.0, -1.0))
    return ends


def test_faces_and_probes_agree_on_every_decided_end():
    """Every end of the pinned holes is decided by its faces, and each answer
    equals the probes'."""

    decided = 0
    for make_hole in HOLES.values():
        part = _plate(make_hole)
        topology = _end_topology(part)
        inside = _MaterialTest(part)
        for end in _bore_ends(part):
            verdict = topology(*end)
            assert verdict is not None
            assert verdict == _end_is_open(inside, *end[1:])
            decided += 1
    assert decided == 2 * 8  # eight bores across the six plates


def test_several_solids_are_left_to_the_probes():
    """A probe can land in a solid that does not touch the hole: a plate laid
    on top of a through hole closes it. The faces of one solid cannot see
    that, so shapes of several solids are not answered from faces."""

    lower = Box(30, 30, 10) - Cylinder(3, 10)
    upper = Pos(0, 0, 10) * Box(30, 30, 10)
    stack = Compound([lower, upper])
    assert _end_topology(stack) is None

    [hole] = [feature for feature in _detected_topology_features(stack, "stack") if feature["kind"] == "cylindrical_hole"]
    assert hole["through"] is False
    assert hole["depth"] == pytest.approx(10.0)
    assert _holes(_detected_topology_features(lower, "lower")) == [("cylindrical_hole", 6.0, True, None, None)]


def test_end_on_a_sloped_face_is_left_to_the_probes():
    """A hole leaving the part through a sloped face ends in a curve that is
    not a circle, so its faces do not decide that end."""

    block = Box(30, 30, 20) - Rot(20, 0, 0) * Pos(0, 0, 15) * Box(80, 80, 20)
    part = block - Cylinder(3, 60)
    topology = _end_topology(part)
    ends = _bore_ends(part)
    verdicts = sorted((verdict for verdict in (topology(*end) for end in ends)), key=repr)
    assert verdicts == [None, True]  # the flat bottom face decides its end

    [hole] = [feature for feature in _detected_topology_features(part, "block") if feature["kind"] == "cylindrical_hole"]
    assert hole["through"] is True


def test_end_whose_faces_disagree_is_left_to_the_probes():
    """A bore rising to the foot of a step: half its end circle meets the
    open face beside the step, half meets the material of the step."""

    block = Box(30, 30, 10) + Pos(-7.5, 0, 7.5) * Box(15, 30, 5)
    part = block - Cylinder(3, 10)
    topology = _end_topology(part)
    verdicts = {end[3] > 0: topology(*end) for end in _bore_ends(part)}
    assert verdicts == {True: None, False: True}

    [hole] = [feature for feature in _detected_topology_features(part, "block") if feature["kind"] == "cylindrical_hole"]
    assert hole["through"] is False
    assert hole["depth"] == pytest.approx(10.0)


@pytest.mark.parametrize(
    ("included_angle", "decided"),
    [(90.0, None), (118.0, False)],
    ids=["90_degree_point", "118_degree_point"],
)
def test_cone_bottom_near_the_probe_direction_is_left_to_the_probes(included_angle, decided):
    """A probe sits 135 degrees from the outward radial direction. A bottom
    cone of 90 degrees runs along that direction, so its curvature could put
    a probe on either side and the faces do not decide; a 118 degree drill
    point closes the end."""

    point_height = 3 / tan(radians(included_angle / 2))
    # A 6 mm deep bore from the top face (z = 5) with the cone below it.
    drill = Pos(0, 0, 2) * Cylinder(3, 6) + Pos(0, 0, -1 - point_height / 2) * Cone(0, 3, point_height)
    part = Box(30, 30, 10) - drill
    topology = _end_topology(part)
    inside = _MaterialTest(part)
    verdicts = {}
    for end in _bore_ends(part):
        verdicts[end[3] > 0] = topology(*end)
        if verdicts[end[3] > 0] is not None:
            assert verdicts[end[3] > 0] == _end_is_open(inside, *end[1:])
    assert verdicts == {True: True, False: decided}

    [hole] = [feature for feature in _detected_topology_features(part, "plate") if feature["kind"] == "cylindrical_hole"]
    assert hole["through"] is False
    assert hole["depth"] == pytest.approx(6.0)
