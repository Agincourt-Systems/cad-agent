"""ADR 0075: the folded sheet-metal solid is drawn at the true inside radius.

Each folded bend is an annular sector with inside radius ``inside_radius`` and
outside radius ``inside_radius + t``. The k-factor changes only the bend
allowance, so the developed length and the flat pattern must equal the values
captured from master before ADR 0075 (the literals below), while the folded
legs keep their stated straight lengths and move with the true radius.
"""

import math

import pytest

from cadx.sheetmetal import MIN_OUTSIDE_ARC_MM, bend, bend_chain


def _cylinder_faces(solid):
    return [face for face in solid.faces() if str(face.geom_type).endswith("CYLINDER")]


def _bbox(solid):
    box = solid.bounding_box()
    return [box.min.X, box.min.Y, box.min.Z, box.max.X, box.max.Y, box.max.Z]


@pytest.mark.kernel
@pytest.mark.parametrize(
    "inside_radius,k_factor,thickness",
    [(3.0, 0.44, 3.0), (1.0, 0.33, 2.0), (2.0, 0.5, 1.5), (0.2, 0.33, 3.0), (5.0, 0.0, 0.8)],
)
def test_folded_bend_surfaces_have_the_stated_radii(inside_radius, k_factor, thickness):
    # (0.2, 0.33, 3) is the ADR 0064 review example, rejected there because
    # its traced inside fibre had radius 0.2 + (0.33 - 0.5) * 3 = -0.31 mm.
    part = bend(40, 25, angle_deg=90, inside_radius=inside_radius, k_factor=k_factor,
                thickness=thickness, width=20)
    assert part.folded.is_valid
    radii = sorted(face.radius for face in _cylinder_faces(part.folded))
    assert len(radii) == 2
    assert radii[0] == pytest.approx(inside_radius, abs=1e-6)
    assert radii[1] == pytest.approx(inside_radius + thickness, abs=1e-6)
    # The bend table reports the radius the folded solid now has.
    assert part.bends[0]["inside_radius"] == pytest.approx(radii[0], abs=1e-6)


# Flat-side outputs captured from master (83f023a) before ADR 0075:
# (flanges, bends, thickness, width, holes, developed_length, bend-line x,
#  flat-profile area, hole centres).
_MASTER = [
    ([40.0, 25.0], [{"angle_deg": 90, "inside_radius": 3.0, "k_factor": 0.44}], 3.0, 30.0, None,
     71.78584013175396, [43.39292006587698], 2153.5752039526187, []),
    ([40.0, 25.0], [{"angle_deg": 90, "inside_radius": 1.0, "k_factor": 0.33}], 2.0, 20.0, None,
     67.60752190247953, [41.30376095123977], 1352.1504380495908, []),
    ([40.0, 25.0], [{"angle_deg": 90, "inside_radius": 2.0, "k_factor": 0.5}], 1.5, 20.0, None,
     69.31968989868597, [42.15984494934298], 1386.3937979737193, []),
    ([30.0, 50.0, 30.0], [{"angle_deg": 90, "inside_radius": 2.0, "k_factor": 0.4}] * 2, 2.0, 40.0, None,
     118.79645943005141, [32.19911485751285, 86.59734457253856], 4751.858377202056, []),
    ([30.0, 50.0, 30.0],
     [{"angle_deg": 135, "inside_radius": 2.0, "k_factor": 0.4, "direction": "down"},
      {"angle_deg": 45, "inside_radius": 5.0, "k_factor": 0.3}], 2.0, 40.0, None,
     120.99557428756428, [33.29867228626928, 88.79645943005141], 4839.822971502571, []),
    ([60.0, 40.0], [{"angle_deg": 90, "inside_radius": 2.0, "k_factor": 0.44}], 2.0, 30.0,
     [{"flange": 0, "u": 20.0, "v": 5.0, "diameter": 6.0},
      {"flange": 1, "u": 25.0, "v": -4.0, "diameter": 5.0},
      {"flange": 1, "u": 10.0, "v": 3.0, "length": 6.0, "width": 4.0}],
     104.5238934211693, [62.26194671058465], 3063.807514667835,
     [[20.0, 5.0, 0.0], [89.5238934211693, -4.0, 0.0], [74.5238934211693, 3.0, 0.0]]),
    ([50.0, 40.0], [{"angle_deg": 180, "inside_radius": 3.0, "k_factor": 0.44}], 3.0, 30.0, None,
     103.57168026350791, [56.78584013175396], 3107.150407905237, []),
]


@pytest.mark.kernel
@pytest.mark.parametrize("case", _MASTER)
def test_developed_length_and_flat_pattern_equal_master(case):
    flanges, bends, thickness, width, holes, developed, bend_xs, area, centres = case
    part = bend_chain(flanges, bends, thickness=thickness, width=width, holes=holes)
    assert part.developed_length == developed
    assert [row["line"] for row in part.bends] == [[[x, -width / 2], [x, width / 2]] for x in bend_xs]
    assert [line.start_point().X for line in part.bend_lines] == bend_xs
    assert [hole["center"] for hole in part.holes] == centres
    assert part.flat_profile.area == pytest.approx(area, rel=1e-12)


@pytest.mark.kernel
def test_l_and_u_bracket_bounding_boxes_move_by_half_minus_k_times_t_per_corner():
    # ADR 0075 decision 3: t 3, R 3, k 0.44, so each 90 degree corner moves the
    # next leg by (0.5 - 0.44) * 3 = 0.18 mm along both axes. L: x = 40 + R + t,
    # z = 25 + R + t. U: x = 30 + R + t, z = 40 + 2 * (R + t).
    spec = {"angle_deg": 90, "inside_radius": 3.0, "k_factor": 0.44}
    l_part = bend(40, 25, angle_deg=90, inside_radius=3, k_factor=0.44, thickness=3, width=30)
    assert _bbox(l_part.folded) == pytest.approx([0, -30, 0, 46.0, 0, 31.0], abs=1e-6)
    u_part = bend_chain([30.0, 40.0, 30.0], [spec, spec], thickness=3.0, width=30.0)
    assert _bbox(u_part.folded) == pytest.approx([0, -30, 0, 36.0, 0, 52.0], abs=1e-6)


@pytest.mark.kernel
def test_general_angle_places_the_next_leg_from_the_mid_surface_radius():
    # 135 degree up bend, legs 30 and 20, R 2, t 2 (h = 1, m = R + h = 3).
    # Leg 1 starts at (30 + m sin 135, h + m (1 - cos 135)) and runs 20 mm along
    # (cos 135, sin 135); its upper corner is offset h along (-sin 135, cos 135)
    # reversed, i.e. +h * (sin 45, sin 45). The outside arc (radius R + t = 4,
    # centre (30, h + m)) passes angle 0, so x_max = 30 + 4.
    s = math.sqrt(0.5)
    z_max = 1 + 3 * (1 + s) + 20 * s + s
    x_min = 30 + 3 * s - 20 * s - s
    part = bend(30, 20, angle_deg=135, inside_radius=2, k_factor=0.3, thickness=2, width=10)
    assert _bbox(part.folded) == pytest.approx([min(0.0, x_min), -10, 0, 34.0, 0, z_max], abs=1e-6)


@pytest.mark.kernel
def test_folded_geometry_does_not_depend_on_k_factor():
    low = bend(40, 25, angle_deg=90, inside_radius=1, k_factor=0.25, thickness=2, width=20)
    high = bend(40, 25, angle_deg=90, inside_radius=1, k_factor=0.5, thickness=2, width=20)
    assert low.developed_length < high.developed_length
    assert _bbox(low.folded) == pytest.approx(_bbox(high.folded), abs=1e-9)
    assert low.folded.volume == pytest.approx(high.folded.volume, rel=1e-12)


@pytest.mark.kernel
def test_folded_volume_is_legs_plus_annular_sectors():
    # ADR 0075 decision 5: t * w * (sum(legs) + theta * (R + t / 2)).
    part = bend(40, 25, angle_deg=90, inside_radius=3, k_factor=0.44, thickness=3, width=30)
    expected = 3 * 30 * (65 + math.pi / 2 * 4.5)
    assert part.folded.volume == pytest.approx(expected, rel=1e-9)
    assert expected == pytest.approx(6486.17, abs=0.01)


@pytest.mark.kernel
def test_holes_on_both_sides_of_a_bend_sit_at_their_leg_distance():
    # Leg 0 lies on z in [0, t]; leg 1 is vertical on x in [60 + R, 60 + R + t]
    # and starts at z = R + t (the end of the bend). Width runs over y in
    # [-30, 0], so v maps to y = v - 15.
    radius, t = 2.0, 2.0
    holes = [{"flange": 0, "u": 20.0, "v": 5.0, "diameter": 6.0},
             {"flange": 1, "u": 25.0, "v": -4.0, "diameter": 5.0}]
    part = bend(60, 40, angle_deg=90, inside_radius=radius, k_factor=0.44, thickness=t, width=30,
                holes=holes)
    plain = bend(60, 40, angle_deg=90, inside_radius=radius, k_factor=0.44, thickness=t, width=30)
    folded = part.folded
    assert folded.is_valid

    expected = {
        3.0: ((20.0, -10.0, t / 2), (0.0, 0.0, 1.0)),
        2.5: ((60 + radius + t / 2, -19.0, radius + t + 25.0), (1.0, 0.0, 0.0)),
    }
    for face in _cylinder_faces(folded):
        if round(face.radius, 6) not in expected:
            continue  # the bend's own inside and outside surfaces
        centre, axis = expected.pop(round(face.radius, 6))
        assert list(face.bounding_box().center()) == pytest.approx(list(centre), abs=1e-6)
        direction = face.axis_of_rotation.direction
        assert abs(sum(c * a for c, a in zip(list(direction), axis, strict=True))) == pytest.approx(1.0, abs=1e-9)
    assert expected == {}

    # The axis passes through flange material: material surrounds each hole,
    # the hole itself is empty, and each cut removes a full prism.
    assert not folded.is_inside((20.0, -10.0, 1.0))
    assert not folded.is_inside((63.0, -19.0, 29.0))
    assert folded.is_inside((20.0, -10.0 + 3.5, 1.0))
    assert folded.is_inside((63.0, -19.0, 29.0 + 3.0))
    removed = math.pi * (3.0**2 + 2.5**2) * t
    assert plain.folded.volume - folded.volume == pytest.approx(removed, rel=1e-6)


@pytest.mark.kernel
@pytest.mark.parametrize("direction", ["up", "down"])
def test_closed_hem_with_zero_inside_radius_builds(direction):
    # R 0 at 180 degrees: the legs touch along leg 1; the bend is a half disc of
    # radius t. Box: x to 40 + t, z over 2 * t.
    part = bend(40, 30, angle_deg=180, inside_radius=0, k_factor=0.44, thickness=3, width=30,
                direction=direction)
    assert part.folded.is_valid
    assert part.folded.volume == pytest.approx(3 * 30 * (70 + math.pi * 1.5), rel=1e-9)
    box = _bbox(part.folded)
    assert box[3] == pytest.approx(43.0, abs=1e-6)
    assert box[5] - box[2] == pytest.approx(6.0, abs=1e-6)


def _smallest_printed_angle(**kwargs):
    with pytest.raises(ValueError) as info:
        bend(30, 20, k_factor=0.44, width=10, **kwargs)
    message = str(info.value)
    assert "bend 0" in message
    return float(message.split("angle_deg >= ")[1].split()[0])


def test_outside_arc_below_the_kernel_limit_is_rejected_with_the_smallest_angle():
    # 1e-4 degrees on 0.05 mm foil with R 0: outside arc 0.05 * 1.75e-6 mm.
    printed = _smallest_printed_angle(angle_deg=1e-4, inside_radius=0, thickness=0.05)
    exact = math.degrees(MIN_OUTSIDE_ARC_MM / 0.05)
    assert exact <= printed <= exact * 1.01
    # A larger inside radius lengthens the outside arc and lowers the limit.
    printed = _smallest_printed_angle(angle_deg=1e-6, inside_radius=2.0, thickness=0.05)
    exact = math.degrees(MIN_OUTSIDE_ARC_MM / 2.05)
    assert exact <= printed <= exact * 1.01


@pytest.mark.kernel
def test_smallest_printed_angle_builds():
    printed = _smallest_printed_angle(angle_deg=1e-4, inside_radius=0, thickness=0.05)
    part = bend(30, 20, angle_deg=printed, inside_radius=0, k_factor=0.44, thickness=0.05, width=10)
    assert part.folded.is_valid


def test_negative_neutral_radius_is_rejected():
    # R 1, k -0.5, t 3: R + k t = -0.5 would make the bend allowance negative.
    with pytest.raises(ValueError) as info:
        bend(30, 20, angle_deg=90, inside_radius=1, k_factor=-0.5, thickness=3, width=10)
    assert "bend 0" in str(info.value)
    assert "k_factor" in str(info.value)
