"""A blind hole is closed however gradually its bottom closes.

A hole is ``through`` when both ends of its cylinder are open (ADR 0066).
The end test asks whether there is material 1e-3 mm beyond the end, on a
ring 1e-3 mm inside the wall. A ball end leaves the wall tangentially and a
drill point sharper than 90 degrees leaves it at less than 45 degrees to the
axis, so neither has come 1e-3 mm inward at that depth, and both holes were
reported ``through: true`` (LOG.md, 2026-12-01, item D1). These tests pin the
detected ``through`` and ``depth`` of holes with shaped bottoms, shaped
mouths, steps, and openings into other cavities, in two poses.
"""

from __future__ import annotations

from math import radians, tan
from typing import Any

import pytest

pytestmark = pytest.mark.kernel
build123d = pytest.importorskip("build123d")

from build123d import (  # noqa: E402
    Align,
    Box,
    Compound,
    Cone,
    Cylinder,
    Location,
    Pos,
    Rot,
    Sphere,
    Torus,
    fillet,
)

from cadx.inspector import _detected_topology_features  # noqa: E402

TILT = Location((3, -2, 1), (17, 29, 41))
POSES = pytest.mark.parametrize("placement", [Location(), TILT], ids=["axis_aligned", "tilted"])

# Every blind hole below is an 8 mm bore from the top face (z = 15) down to
# z = -5, so 20 mm long, with its bottom shape below z = -5.
BORE = Pos(0, 0, 5) * Cylinder(4, 20)


def _block() -> Any:
    """40 x 40 x 30 block, z from -15 to 15."""

    return Box(40, 40, 30)


def _tall_block() -> Any:
    """40 x 40 x 60 block with its top at z = 15, deep enough for a 30
    degree point."""

    return Pos(0, 0, -15) * Box(40, 40, 60)


def _point_height(included_angle: float, radius: float = 4.0) -> float:
    return radius / tan(radians(included_angle / 2))


def _pointed(included_angle: float) -> Any:
    height = _point_height(included_angle)
    return _tall_block() - BORE - Pos(0, 0, -5 - height / 2) * Cone(0, 4, height)


def _ball() -> Any:
    return _block() - BORE - Pos(0, 0, -5) * Sphere(4)


# A 90 degree countersink, radius 4 to 6, 2 mm deep at the top face.
SINK = Pos(0, 0, 14) * Cone(4, 6, 2)


def _filleted(shape: Any, at_z: float) -> Any:
    """``shape`` with a 1 mm fillet on its circular edges at height ``at_z``."""

    edges = [edge for edge in shape.edges() if edge.geom_type.name == "CIRCLE" and abs(edge.center().Z - at_z) < 1e-6]
    return fillet(edges, 1.0)


def _conical_step(included_angle: float) -> Any:
    """A 12 mm bore 10 mm deep that narrows through a cone of the given
    angle into a 6 mm bore through the rest of the block."""

    height = 3 / tan(radians(included_angle / 2))
    return _block() - Pos(0, 0, 10) * Cylinder(6, 10) - Pos(0, 0, 5 - height / 2) * Cone(3, 6, height) - Cylinder(3, 30)


def _bent_channel() -> Any:
    """A 4 mm bore down from the top face that turns through a quarter torus
    into a 4 mm bore out of the side face."""

    bend = Rot(-90, 0, 0) * Torus(10, 2, major_angle=90, align=Align.NONE)
    return _block() - Pos(10, 0, 7.5) * Cylinder(2, 15) - bend - Pos(-10, 0, -10) * Rot(0, 90, 0) * Cylinder(2, 20)


SHAPES = {
    "ball": _ball,
    "point_30": lambda: _pointed(30),
    "point_60": lambda: _pointed(60),
    "point_90": lambda: _pointed(90),
    "point_118": lambda: _pointed(118),
    "flat": lambda: _block() - BORE,
    "ball_countersunk": lambda: _ball() - SINK,
    "point_60_countersunk": lambda: _pointed(60) - SINK,
    "through_countersunk_both_sides": lambda: (
        _block() - Cylinder(4, 30) - Pos(0, 0, 14) * Cone(4, 6, 2) - Pos(0, 0, -14) * Cone(6, 4, 2)
    ),
    "through_filleted_mouth": lambda: _filleted(_block() - Cylinder(4, 30), 15),
    "blind_filleted_floor": lambda: _filleted(_block() - BORE, -5),
    "stepped": lambda: _block() - Pos(0, 0, 10) * Cylinder(6, 10) - Cylinder(3, 30),
    "conical_step_60": lambda: _conical_step(60),
    "conical_step_118": lambda: _conical_step(118),
    "taper_out_of_the_part": lambda: (
        _block() - BORE - Pos(0, 0, -5 - _point_height(30) / 2) * Cone(0, 4, _point_height(30))
    ),
    "into_cross_bore": lambda: _block() - Pos(0, 0, 7.5) * Cylinder(3, 15) - Rot(0, 90, 0) * Cylinder(5, 40),
    "into_spherical_cavity": lambda: _block() - Pos(0, 0, 8) * Cylinder(2, 14) - Sphere(6),
    "bent_channel": _bent_channel,
}

# Per shape: each detected cylindrical or conical hole as (kind, diameter or
# narrow diameter, through, depth, countersinks a detected bore). A closed
# hole's depth is its cylinder's length, as for a flat-bottomed hole; a cone
# point reports its own depth on its conical_hole.
EXPECTED = {
    # The bottom closes over the axis: closed, whatever its shape.
    "ball": [("cylindrical_hole", 8.0, False, 20.0, None)],
    "point_30": [("cylindrical_hole", 8.0, False, 20.0, None), ("conical_hole", 0.0, None, _point_height(30), None)],
    "point_60": [("cylindrical_hole", 8.0, False, 20.0, None), ("conical_hole", 0.0, None, _point_height(60), None)],
    "point_90": [("cylindrical_hole", 8.0, False, 20.0, None), ("conical_hole", 0.0, None, _point_height(90), None)],
    "point_118": [("cylindrical_hole", 8.0, False, 20.0, None), ("conical_hole", 0.0, None, _point_height(118), None)],
    "flat": [("cylindrical_hole", 8.0, False, 20.0, None)],
    # A countersink at the mouth opens the top end; the bottom stays closed.
    "ball_countersunk": [("cylindrical_hole", 8.0, False, 18.0, None), ("conical_hole", 8.0, None, 2.0, True)],
    "point_60_countersunk": [
        ("cylindrical_hole", 8.0, False, 18.0, None),
        ("conical_hole", 8.0, None, 2.0, True),
        ("conical_hole", 0.0, None, _point_height(60), None),
    ],
    # Widening ends are open.
    "through_countersunk_both_sides": [
        ("cylindrical_hole", 8.0, True, None, None),
        ("conical_hole", 8.0, None, 2.0, True),
        ("conical_hole", 8.0, None, 2.0, True),
    ],
    "through_filleted_mouth": [("cylindrical_hole", 8.0, True, None, None)],
    # A fillet at the floor narrows to the flat floor: closed, the cylinder
    # 1 mm shorter.
    "blind_filleted_floor": [("cylindrical_hole", 8.0, False, 19.0, None)],
    # ADR 0066: the wide bore of a step ends on its shoulder; the narrow bore
    # opens into the wide one and out of the part. A conical shoulder closes
    # the wide bore at any angle, as a flat one does.
    "stepped": [("cylindrical_hole", 12.0, False, 10.0, None), ("cylindrical_hole", 6.0, True, None, None)],
    "conical_step_60": [
        ("cylindrical_hole", 12.0, False, 10.0, None),
        ("cylindrical_hole", 6.0, True, None, None),
        ("conical_hole", 6.0, None, 3 / tan(radians(30)), True),
    ],
    "conical_step_118": [
        ("cylindrical_hole", 12.0, False, 10.0, None),
        ("cylindrical_hole", 6.0, True, None, None),
        ("conical_hole", 6.0, None, 3 / tan(radians(59)), True),
    ],
    # The bore ends on a taper that narrows to a 2.64 mm opening in the bottom
    # face: like the wide bore of a step, the bore is closed; the taper's
    # nonzero narrow diameter says the hole goes on.
    "taper_out_of_the_part": [
        ("cylindrical_hole", 8.0, False, 20.0, None),
        ("conical_hole", 8.0 - 2 * 10.0 * tan(radians(15)), None, 10.0, None),
    ],
    # A hole that opens into another cavity is open at that end.
    "into_cross_bore": [("cylindrical_hole", 6.0, True, None, None), ("cylindrical_hole", 10.0, True, None, None)],
    "into_spherical_cavity": [("cylindrical_hole", 4.0, True, None, None)],
    "bent_channel": [("cylindrical_hole", 4.0, True, None, None), ("cylindrical_hole", 4.0, True, None, None)],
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
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_through_and_depth_of_shaped_holes(shape, placement):
    part = SHAPES[shape]().located(placement)
    assert _holes(_detected_topology_features(part, "block")) == _rounded(EXPECTED[shape])


def test_reported_reproduction():
    """The three blocks of the D1 report: ball end, 60 degree point, and
    118 degree drill point, each with a cone that stops 1e-4 mm short of its
    apex."""

    block = Box(40, 40, 30)
    ball = block - Pos(0, 0, 5) * Cylinder(4, 20) - Pos(0, 0, -5) * Sphere(4)
    sharp = block - Pos(0, 0, 5) * Cylinder(4, 20) - Pos(0, 0, -5 - 3.4641) * Cone(0.0001, 4, 6.9282)
    drill = block - Pos(0, 0, 5) * Cylinder(4, 20) - Pos(0, 0, -6.2) * Cone(0.0001, 4, 2.4)
    for part in (ball, sharp, drill):
        [hole] = [feature for feature in _detected_topology_features(part, "block") if feature["kind"] == "cylindrical_hole"]
        assert hole["through"] is False
        assert hole["depth"] == pytest.approx(20.0)


def test_drill_point_cone_record_is_unchanged():
    """The point's own record stays a conical_hole that countersinks
    nothing."""

    [cone] = [feature for feature in _detected_topology_features(_pointed(118), "block") if feature["kind"] == "conical_hole"]
    assert "countersink_of" not in cone
    assert cone["diameter_minor"] == 0.0
    assert cone["included_angle_deg"] == pytest.approx(118.0)


def test_loose_faces_beside_a_solid_are_not_read_as_material():
    """A shell of the ball-end block inside the bounding box of a separate
    tube: the shell encloses nothing, so its hole is open, and neither end
    test may look up the shell's edges among the tube's faces."""

    from build123d import Shell

    tube = Cylinder(60, 40) - Cylinder(55, 40)
    mixed = Compound([tube, Shell(_ball().faces())])
    holes = [feature for feature in _detected_topology_features(mixed, "mixed") if feature["kind"] == "cylindrical_hole"]
    [hole] = [feature for feature in holes if feature["diameter"] == pytest.approx(8.0)]
    assert hole["through"] is True


def test_ball_end_in_a_shape_of_several_solids_is_closed():
    """With several solids the end faces do not answer the probe question
    (a probe can land in another solid), but a bottom that closes over the
    axis closes the hole whatever the other solids are."""

    stack = Compound([_ball(), Pos(100, 0, 0) * Box(10, 10, 10)])
    [hole] = [feature for feature in _detected_topology_features(stack, "stack") if feature["kind"] == "cylindrical_hole"]
    assert hole["through"] is False
    assert hole["depth"] == pytest.approx(20.0)
