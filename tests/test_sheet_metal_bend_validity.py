"""ADR 0064: bend_chain rejects bends its folded-solid model cannot build.

The ADR 0034 folded solid has an inside-fibre radius
``r_i = inside_radius + (k_factor - 0.5) * thickness``. The ADR's rule accepts a
bend only when ``0 < angle_deg <= 180`` and the inside-fibre arc
``r_i * radians(angle_deg)`` is at least 0.01 mm. These tests check that every
accepted bend builds a valid solid, that every rejection names the bend and the
value to change, and that an invalid solid is never returned.
"""

import math

import pytest


from cadx.sheetmetal import bend, bend_chain


MIN_INSIDE_ARC_MM = 0.01  # ADR 0064 decision 2


def _min_inside_radius(k_factor: float, thickness: float, angle_deg: float) -> float:
    """Exact inside radius at which the ADR 0064 rule starts to accept."""

    return (0.5 - k_factor) * thickness + MIN_INSIDE_ARC_MM / math.radians(angle_deg)


def _good_bend(**overrides):
    return {"angle_deg": 90.0, "inside_radius": 3.0, "k_factor": 0.44, "direction": "up", **overrides}


@pytest.mark.kernel
def test_review_example_is_rejected_with_the_smallest_working_radius():
    """Inside radius 0.2, k 0.33, t 3 gives r_i = -0.31: the review's invalid solid."""
    pytest.importorskip("build123d")

    with pytest.raises(ValueError) as info:
        bend(40, 25, angle_deg=90, inside_radius=0.2, k_factor=0.33, thickness=3, width=30)
    message = str(info.value)
    assert "bend 0" in message
    assert "inside_radius" in message
    # The printed minimum is rounded up to 0.001 mm, so it must itself build.
    smallest = math.ceil(_min_inside_radius(0.33, 3.0, 90.0) * 1000.0) / 1000.0
    assert f"{smallest:.3f}" in message
    part = bend(40, 25, angle_deg=90, inside_radius=smallest, k_factor=0.33, thickness=3, width=30)
    assert part.folded.is_valid


def test_chain_rejection_names_the_offending_bend_index():
    sharp = _good_bend(inside_radius=0.0, k_factor=0.3)
    with pytest.raises(ValueError, match="bend 1"):
        bend_chain([30.0, 40.0, 30.0], [_good_bend(), sharp], thickness=3.0, width=30.0)


@pytest.mark.parametrize("angle", [0.0, -10.0, 180.5, 270.0, 360.0])
def test_angle_outside_range_names_the_allowed_range(angle):
    with pytest.raises(ValueError) as info:
        bend(40, 25, angle_deg=angle, inside_radius=3, k_factor=0.44, thickness=3, width=30)
    assert "bend 0" in str(info.value)
    assert "0 < angle_deg <= 180" in str(info.value)


@pytest.mark.kernel
@pytest.mark.parametrize("direction", ["up", "down"])
def test_hem_at_180_degrees_builds_a_valid_solid(direction):
    pytest.importorskip("build123d")
    part = bend(40, 25, angle_deg=180, inside_radius=3, k_factor=0.44, thickness=3, width=30, direction=direction)
    assert part.folded.is_valid


@pytest.mark.parametrize("key", ["angle_deg", "inside_radius", "k_factor"])
def test_missing_bend_key_is_named(key):
    spec = _good_bend()
    del spec[key]
    with pytest.raises(ValueError) as info:
        bend_chain([30.0, 40.0], [spec], thickness=3.0, width=30.0)
    assert "bend 0" in str(info.value)
    assert repr(key) in str(info.value)


@pytest.mark.parametrize("value", ["three", None, True, float("nan"), float("inf"), [3.0]])
@pytest.mark.parametrize("key", ["angle_deg", "inside_radius", "k_factor"])
def test_non_numeric_bend_value_is_named(key, value):
    with pytest.raises(ValueError) as info:
        bend_chain([30.0, 40.0], [_good_bend(**{key: value})], thickness=3.0, width=30.0)
    assert "bend 0" in str(info.value)
    assert repr(key) in str(info.value)


@pytest.mark.kernel
def test_numpy_scalars_are_accepted_as_numbers():
    pytest.importorskip("build123d")
    np = pytest.importorskip("numpy")
    spec = _good_bend(angle_deg=np.int64(90), inside_radius=np.float64(3.0), k_factor=np.float32(0.44))
    part = bend_chain([30.0, 40.0], [spec], thickness=3.0, width=30.0)
    assert part.folded.is_valid


def test_bad_direction_names_the_bend_index():
    with pytest.raises(ValueError, match="bend 1: direction"):
        bend_chain([30.0, 40.0, 30.0], [_good_bend(), _good_bend(direction="left")], thickness=3.0, width=30.0)


def test_bend_that_is_not_a_mapping_is_rejected():
    with pytest.raises(ValueError, match="bend 0"):
        bend_chain([30.0, 40.0], [(90.0, 3.0, 0.44)], thickness=3.0, width=30.0)


def test_negative_inside_radius_is_rejected_even_when_the_solid_would_build():
    # k 0.9 puts r_i = -0.1 + 0.4 * 3 = 1.1 > 0, so only the sign check stops it.
    with pytest.raises(ValueError, match="inside_radius"):
        bend(40, 25, angle_deg=90, inside_radius=-0.1, k_factor=0.9, thickness=3, width=30)


def _grid():
    for thickness in (0.1, 3.0, 12.0):
        for k_factor in (0.0, 0.44, 0.8):
            for angle in (0.5, 90.0, 180.0):
                for direction in ("up", "down"):
                    exact = _min_inside_radius(k_factor, thickness, angle)
                    floor = max(0.0, exact)
                    yield thickness, k_factor, angle, direction, floor * 1.001 + 1e-9, True
                    yield thickness, k_factor, angle, direction, floor + 1.0, True
                    if exact > 0:
                        yield thickness, k_factor, angle, direction, exact * 0.999, False


@pytest.mark.kernel
@pytest.mark.parametrize("thickness,k_factor,angle,direction,radius,accept", list(_grid()))
def test_grid_accepted_bends_are_valid_and_rejected_bends_raise(
    thickness, k_factor, angle, direction, radius, accept
):
    pytest.importorskip("build123d")
    kwargs = dict(
        angle_deg=angle, inside_radius=radius, k_factor=k_factor,
        thickness=thickness, width=20.0, direction=direction,
    )
    if accept:
        part = bend(30.0, 20.0, **kwargs)
        assert part.folded.is_valid
        # Validation must not alter the ADR 0034 geometry: volume is conserved.
        assert part.folded.volume == pytest.approx(part.developed_length * thickness * 20.0, rel=1e-4)
    else:
        with pytest.raises(ValueError, match="bend 0"):
            bend(30.0, 20.0, **kwargs)


@pytest.mark.kernel
def test_chain_that_folds_through_itself_raises_instead_of_returning_invalid_solid():
    pytest.importorskip("build123d")
    # Three 90 degree up bends: the third leg is shorter than the first, so the
    # last leg comes down at x ~= 15.7 and passes through the base leg.
    with pytest.raises(ValueError, match="not a valid solid"):
        bend_chain([40.0, 30.0, 20.0, 60.0], [_good_bend()] * 3, thickness=3.0, width=30.0)


@pytest.mark.kernel
def test_two_up_hems_that_collide_raise_instead_of_a_kernel_error():
    pytest.importorskip("build123d")
    hem = _good_bend(angle_deg=180.0)
    with pytest.raises(ValueError, match="not a valid solid"):
        bend_chain([40.0, 30.0, 40.0], [hem, hem], thickness=3.0, width=30.0)


@pytest.mark.kernel
def test_zero_length_leg_raises_a_clear_error():
    pytest.importorskip("build123d")
    with pytest.raises(ValueError, match="not a valid solid"):
        bend(0, 30, angle_deg=90, inside_radius=3, k_factor=0.44, thickness=3, width=30)
