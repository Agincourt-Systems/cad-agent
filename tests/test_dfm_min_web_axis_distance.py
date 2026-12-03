"""ADR 0086: ``min_web`` measures between hole axes, within one wall.

The rule measured the 3D distance between feature centers. A detected hole's
center is the middle of its own cylinder, so that distance mixed the distance
between the axes with an offset along them: equal bores in the two walls of a
clevis reported the wall separation as a web, and a counterbore's wide bore
(centered above the plate's middle) reported a web that was too large.

The synthetic tests build ``spatial.json`` records as the inspector writes
them and need no kernel; the kernel tests run detection on real parts.
"""

from __future__ import annotations

from math import sqrt

import pytest

from cadx.dfm import evaluate_manufacturability


def _obj(size):
    return {"id": "obj.part", "label": "part", "bbox": {"min": [0, 0, 0], "max": list(size), "size": list(size)}}


def _hole(feature_id, center, diameter, axis=(0, 0, 1), *, length=None, depth=None, detected=True, **extra):
    """A hole as detection records it: ``length`` when through, else ``depth``."""

    hole = {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "diameter": diameter,
        "center": list(center),
        "source_object": "obj.part",
        "through": depth is None,
        **extra,
    }
    if axis is not None:
        hole["axis"] = list(axis)
    if length is not None:
        hole["length"] = length
    if depth is not None:
        hole["depth"] = depth
    if detected:
        hole["detected"] = True
    return hole


def _web(features, minimum, size=(60, 40, 10)):
    spatial = {"objects": [_obj(size)], "features": features}
    return evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": minimum}]})


def _observed(result):
    return {tuple(violation["features"]): violation["observed"] for violation in result["violations"]}


# ------------------------------------------------- holes on one axis line


@pytest.mark.parametrize("length", [3.0, None], ids=["with-length", "without-length"])
def test_equal_bores_through_two_walls_have_no_web(length):
    """A clevis: one 4 mm drilling through two 3 mm walls 6 mm apart."""

    features = [
        _hole("feat.near", [1.5, 20, 10], 4.0, (1, 0, 0), length=length),
        _hole("feat.far", [10.5, 20, 10], 4.0, (-1, 0, 0), length=length),
    ]

    result = _web(features, 6.0, size=(12, 40, 20))

    assert result["status"] == "pass"
    assert result["violations"] == []


def test_equal_bores_just_off_one_axis_line_are_two_holes():
    """0.06 mm apart is beyond the 0.05 mm band: the holes overlap in one wall."""

    features = [
        _hole("feat.a", [20, 20, 5], 4.0, length=10.0),
        _hole("feat.b", [20.06, 20, 5], 4.0, length=10.0),
    ]

    assert _observed(_web(features, 2.0)) == {("feat.a", "feat.b"): pytest.approx(0.06 - 4.0)}


# --------------------------------------------- holes that share a wall

# A 10 mm plate. A 4 mm hole counterbored to 8 mm, 3 mm deep from the top: the
# narrow bore's cylinder runs z 0..7, the wide bore's 7..10. A plain 4 mm hole
# 10 mm away runs z 0..10.
NARROW = _hole("feat.narrow", [20, 20, 3.5], 4.0, length=7.0)
WIDE = _hole("feat.wide", [20, 20, 8.5], 8.0, depth=3.0)
PLAIN = _hole("feat.plain", [30, 20, 5], 4.0, length=10.0)


def test_a_hole_next_to_a_counterbore_is_measured_between_the_axes():
    """The centers are 3.5 mm apart along the axis; the web is 10 - 4 - 2."""

    result = _web([NARROW, WIDE, PLAIN], 4.5)

    assert _observed(result) == {("feat.wide", "feat.plain"): pytest.approx(4.0)}


def test_the_narrow_bore_keeps_its_own_web():
    assert _observed(_web([NARROW, WIDE, PLAIN], 7.0)) == {
        ("feat.narrow", "feat.plain"): pytest.approx(6.0),
        ("feat.wide", "feat.plain"): pytest.approx(4.0),
    }


def test_a_tilted_pair_is_measured_perpendicular_to_its_axis():
    unit = (1 / sqrt(2), 1 / sqrt(2), 0.0)
    across = (-1 / sqrt(2), 1 / sqrt(2), 0.0)
    base = [20.0, 20.0, 5.0]
    # 9 mm across the axis and 2 mm along it.
    other = [base[i] + 9.0 * across[i] + 2.0 * unit[i] for i in range(3)]
    features = [
        _hole("feat.a", base, 4.0, unit, length=10.0),
        _hole("feat.b", other, 4.0, (-unit[0], -unit[1], 0.0), length=10.0),
    ]

    assert _observed(_web(features, 6.0)) == {("feat.a", "feat.b"): pytest.approx(5.0)}


def test_a_countersunk_hole_is_still_widened_to_its_surface_diameter():
    sink = {
        "id": "feat.sink",
        "kind": "conical_hole",
        "diameter_major": 8.0,
        "diameter_minor": 4.0,
        "axis": [0, 0, 1],
        "center": [30, 20, 9],
        "countersink_of": "feat.plain",
        "source_object": "obj.part",
    }

    [violation] = _web([WIDE, PLAIN, sink], 3.0)["violations"]

    assert violation["features"] == ["feat.wide", "feat.plain"]
    assert violation["observed"] == pytest.approx(10.0 - 4.0 - 4.0)
    assert violation["countersinks"] == [{"feature": "feat.plain", "countersink": "feat.sink", "diameter": 8.0}]


def test_a_confirmed_publication_centered_on_a_face_shares_the_wall():
    """A publication keeps its own center, here on the bottom face, and gains
    ``length`` from detection; its interval is taken as ``center ± length``."""

    published = _hole("feat.mount", [30, 20, 0], 4.0, length=10.0, detected=False, confirmed_by_detection=True)

    assert _observed(_web([WIDE, published], 4.5)) == {("feat.wide", "feat.mount"): pytest.approx(4.0)}


# ------------------------------------------------ holes in different walls


def test_displaced_holes_in_two_walls_have_no_web():
    """Two flanges of a channel 40 mm apart; the holes are 3 mm apart in the
    flange plane. Their axis lines are 3 mm apart and no material joins them."""

    features = [
        _hole("feat.left", [1.5, 10, 10], 5.0, (1, 0, 0), length=3.0),
        _hole("feat.right", [41.5, 13, 10], 5.0, (1, 0, 0), length=3.0),
    ]

    assert _web(features, 3.0, size=(43, 40, 20))["violations"] == []


def test_steps_at_different_heights_of_neighbouring_counterbores_do_not_pair():
    """The narrow bore of one (z 0..7) and the wide bore of the other (z 7..10)
    share no height; the web is between the two wide bores."""

    other_narrow = _hole("feat.narrow2", [30, 20, 3.5], 4.0, length=7.0)
    other_wide = _hole("feat.wide2", [30, 20, 8.5], 8.0, depth=3.0)

    assert _observed(_web([NARROW, WIDE, other_narrow, other_wide], 5.0)) == {
        ("feat.wide", "feat.wide2"): pytest.approx(2.0),
    }


# --------------------------------------------- pairs measured as before


@pytest.mark.parametrize(
    "plain",
    [
        _hole("feat.plain", [30, 20, 5], 4.0),
        _hole("feat.plain", [30, 20, 5], 4.0, axis=None, length=10.0),
        _hole("feat.plain", [30, 20, 5], 4.0, (1, 0, 0), length=10.0),
        _hole("feat.plain", [30, 20, 5], 4.0, (0, 0, 0), length=10.0),
        _hole("feat.plain", [30, 20, 5], 4.0, length=0.0),
        _hole("feat.plain", [30, 20, 5], 4.0, length=-10.0),
        _hole("feat.plain", [30, 20, 5], 4.0, length="10"),
        _hole("feat.plain", [30, 20, 5], 4.0, length=True),
        _hole("feat.plain", [30, 20, 5], 4.0, length=float("nan")),
        _hole("feat.plain", [30, 20, 5], 4.0, length=float("inf")),
    ],
    ids=["no-span", "no-axis", "perpendicular", "zero-axis", "zero", "negative", "string", "bool", "nan", "inf"],
)
def test_a_pair_without_parallel_axes_or_a_span_keeps_the_center_distance(plain):
    result = _web([WIDE, plain], 5.0)

    assert _observed(result) == {("feat.wide", "feat.plain"): pytest.approx(sqrt(10**2 + 3.5**2) - 4.0 - 2.0)}


def test_a_hole_and_a_slot_keep_the_center_distance():
    slot = {
        "id": "feat.slot",
        "kind": "slot",
        "center": [30, 20, 5],
        "axis": [0, 0, 1],
        "width": 4.0,
        "length": 10.0,
        "source_object": "obj.part",
        "detected": True,
    }

    assert _observed(_web([WIDE, slot], 5.0)) == {
        ("feat.wide", "feat.slot"): pytest.approx(sqrt(10**2 + 3.5**2) - 4.0 - 2.0)
    }


def test_a_malformed_axis_fails_the_check_even_when_the_web_is_wide():
    far = {**PLAIN, "center": [55, 20, 5], "axis": [0, 1]}
    spatial = {"objects": [_obj((60, 40, 10))], "features": [NARROW, far]}

    with pytest.raises(ValueError, match="feat.plain"):
        evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": 1.0}]})


# ------------------------------------------------------------ kernel seam


def _detect(shape):
    from cadx.inspector import _detected_topology_features

    box = shape.bounding_box()
    low, high = [box.min.X, box.min.Y, box.min.Z], [box.max.X, box.max.Y, box.max.Z]
    obj = {"id": "obj.part", "label": "part", "bbox": {"min": low, "max": high, "size": [top - bottom for bottom, top in zip(low, high, strict=True)]}}
    return {"objects": [obj], "features": _detected_topology_features(shape, "part")}


def _holes(spatial):
    return [feature for feature in spatial["features"] if feature["kind"] == "cylindrical_hole"]


@pytest.mark.kernel
def test_a_cross_hole_through_a_real_channel_records_wall_lengths_and_has_no_web():
    pytest.importorskip("build123d")
    from build123d import Box, Cylinder, Pos, Rot

    # 30 mm wide channel with 3 mm walls; a 6 mm cross hole along X.
    channel = Box(30, 40, 20) - Pos(0, 0, 3) * Box(24, 40, 20)
    channel -= Rot(0, 90, 0) * Cylinder(3, 40)
    spatial = _detect(channel)

    holes = _holes(spatial)
    assert len(holes) == 2
    for hole in holes:
        assert hole["through"] is True
        assert hole["length"] == pytest.approx(3.0, abs=1e-6)
        assert "depth" not in hole
    check = {"id": "dfm", "rules": [{"rule": "min_web", "min": 25.0}]}
    assert evaluate_manufacturability(spatial, check)["violations"] == []


@pytest.mark.kernel
def test_a_real_counterbore_next_to_a_hole_reports_the_web_between_the_axes():
    pytest.importorskip("build123d")
    from build123d import Box, Cylinder, Pos

    plate = Box(60, 40, 10)
    plate -= Pos(-5, 0, 0) * Cylinder(2, 10)  # 4 mm through
    plate -= Pos(-5, 0, 3.5) * Cylinder(4, 3)  # 8 mm counterbore, 3 mm deep from the top
    plate -= Pos(5, 0, 0) * Cylinder(2, 10)  # plain 4 mm hole 10 mm away
    spatial = _detect(plate)

    by_size = {(round(hole["diameter"]), hole["through"]): hole for hole in _holes(spatial)}
    wide = by_size[(8, False)]
    assert wide["depth"] == pytest.approx(3.0, abs=1e-6) and "length" not in wide
    assert sorted(round(hole["length"], 6) for hole in _holes(spatial) if hole["through"]) == [7.0, 10.0]
    result = evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": 4.5}]})
    [violation] = result["violations"]
    assert wide["id"] in violation["features"]
    assert violation["observed"] == pytest.approx(4.0, abs=1e-6)


@pytest.mark.kernel
def test_only_a_through_hole_gains_length():
    pytest.importorskip("build123d")
    from build123d import Box, Cylinder, Pos

    block = Box(40, 40, 20)
    block -= Pos(-10, 0, 5) * Cylinder(radius=4, height=10)  # blind
    block += Pos(10, 0, 12.5) * Cylinder(radius=5, height=5)  # boss
    features = {feature["kind"]: feature for feature in _detect(block)["features"]}

    assert "length" not in features["cylindrical_hole"]
    assert "length" not in features["cylindrical_boss"]
