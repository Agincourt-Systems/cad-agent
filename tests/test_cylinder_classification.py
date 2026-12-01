"""ADR 0066: a detected full cylinder is a hole or a boss by which side the
material is on, and a hole is ``through`` when it is open at both ends.

Before ADR 0066 the kind came from whether the cylinder spanned the part's
bounding box, so a blind hole, a hole in a short flange, and both bores of a
counterbore were reported as ``cylindrical_boss``, and a solid shaft as a
through ``cylindrical_hole``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.kernel
pytest.importorskip("build123d")

from build123d import (  # noqa: E402
    Align,
    Axis,
    Box,
    BuildPart,
    CounterSinkHole,
    Cylinder,
    Locations,
    Location,
    Pos,
    Rot,
)

from cadx.inspector import _detected_topology_features  # noqa: E402


def _cylinders(shape, label="p"):
    features = _detected_topology_features(shape, label)
    return [feature for feature in features if feature["kind"] in {"cylindrical_hole", "cylindrical_boss"}]


def _by_diameter(features):
    return {round(feature["diameter"], 4): feature for feature in features}


def _blind_hole_and_boss():
    block = Box(40, 40, 20)
    block -= Pos(-10, 0, 5) * Cylinder(radius=4, height=10)  # blind, opens on the top face
    block += Pos(10, 0, 12.5) * Cylinder(radius=5, height=5)  # boss 5 mm proud of the top face
    return block


def _l_bracket():
    """60 x 20 base, 4 mm thick, with a 30 mm upright; one hole in each leg."""

    bracket = Box(60, 20, 4, align=(Align.MIN, Align.CENTER, Align.MIN))
    bracket += Box(4, 20, 30, align=(Align.MIN, Align.CENTER, Align.MIN))
    bracket -= Pos(30, 0, 2) * Cylinder(3, 10)  # through the base, along Z
    bracket -= Pos(2, 0, 20) * Rot(0, 90, 0) * Cylinder(2.5, 10)  # through the upright, along X
    return bracket


def _counterbore():
    block = Box(30, 30, 20)
    block -= Cylinder(radius=2, height=20)  # 4 mm bore through the block
    block -= Pos(0, 0, 8) * Cylinder(radius=4, height=4)  # 8 mm counterbore, 4 mm deep from the top
    return block


def test_blind_hole_is_a_hole_with_depth_and_boss_is_convex():
    features = _by_diameter(_cylinders(_blind_hole_and_boss(), "block"))

    hole, boss = features[8.0], features[10.0]
    assert hole["kind"] == "cylindrical_hole"
    assert hole["convex"] is False
    assert hole["through"] is False
    assert hole["depth"] == pytest.approx(10.0, abs=1e-6)
    assert "height" not in hole
    assert hole["id"] == "feat.auto_block_cylindrical_hole_1"

    assert boss["kind"] == "cylindrical_boss"
    assert boss["convex"] is True
    assert boss["through"] is False
    assert boss["height"] == pytest.approx(5.0, abs=1e-6)
    assert "depth" not in boss
    assert boss["id"] == "feat.auto_block_cylindrical_boss_1"


def test_hole_through_a_flange_shorter_than_the_part_is_through():
    features = _by_diameter(_cylinders(_l_bracket(), "bracket"))

    for diameter in (6.0, 5.0):
        hole = features[diameter]
        assert hole["kind"] == "cylindrical_hole"
        assert hole["through"] is True
        assert hole["convex"] is False
        assert "depth" not in hole


def test_counterbore_narrow_bore_is_through_and_wide_bore_is_blind():
    features = _by_diameter(_cylinders(_counterbore()))

    bore, counterbore = features[4.0], features[8.0]
    assert bore["kind"] == counterbore["kind"] == "cylindrical_hole"
    assert bore["through"] is True
    assert counterbore["through"] is False
    assert counterbore["depth"] == pytest.approx(4.0, abs=1e-6)


def test_countersunk_through_hole_is_through():
    with BuildPart() as countersunk:
        Box(30, 30, 10)
        with Locations(countersunk.faces().sort_by(Axis.Z)[-1]):
            CounterSinkHole(radius=2, counter_sink_radius=4)

    [hole] = _cylinders(countersunk.part)

    assert hole["kind"] == "cylindrical_hole"
    assert hole["through"] is True


def test_enclosed_cylindrical_cavity_is_not_through():
    block = Box(20, 20, 20) - Cylinder(radius=2, height=4)

    [cavity] = _cylinders(block)

    assert cavity["kind"] == "cylindrical_hole"
    assert cavity["through"] is False
    assert cavity["depth"] == pytest.approx(4.0, abs=1e-6)


def test_solid_shaft_is_a_boss_not_a_through_hole():
    [shaft] = _cylinders(Cylinder(radius=5, height=30), "shaft")

    assert shaft["kind"] == "cylindrical_boss"
    assert shaft["convex"] is True
    assert shaft["through"] is False
    assert shaft["height"] == pytest.approx(30.0, abs=1e-6)


def _summary(features):
    return sorted(
        (
            feature["kind"],
            round(feature["diameter"], 4),
            feature["convex"],
            feature["through"],
            round(feature.get("depth", 0.0), 4),
            round(feature.get("height", 0.0), 4),
        )
        for feature in features
    )


@pytest.mark.parametrize("build", [_l_bracket, _counterbore, _blind_hole_and_boss], ids=["l-bracket", "counterbore", "blind"])
@pytest.mark.parametrize(
    "placement",
    [Location((0, 0, 0), (30, 0, 0)), Location((12, -7, 3), (20, 35, 50))],
    ids=["tilt-x-30", "compound"],
)
def test_classification_survives_a_rigid_placement(build, placement):
    shape = build()

    assert _summary(_cylinders(shape.located(placement))) == _summary(_cylinders(shape))
