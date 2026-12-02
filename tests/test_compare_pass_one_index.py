"""Pass one of ``cadx compare`` (ADR 0071) finds its candidates through a hash grid.

``_geometric_candidates`` must return exactly the pairs that comparing every
left record with every right record returns: same kind and object, and every
locating fact within the compare tolerance. ``_brute_force_candidates`` below
is that full scan, the code pass one used before the index. The inputs aim
at the index's edges: values on and around cell boundaries, magnitudes on
both sides of a power of two (the cell size changes there), pairs exactly at
the tolerance bound, large magnitudes, the absolute-tolerance regime near
zero, coincident records, records without a center, axes compared up to
sign, and malformed or non-finite facts.
"""

import random

import pytest

from cadx.compare import TOLERANCE, _cell_size, _geometric_candidates, _pair_distance

REL, ABS = TOLERANCE["relative"], TOLERANCE["absolute"]


def _brute_force_candidates(left, right):
    candidates = []
    for left_id, old in left.items():
        for right_id, new in right.items():
            if (old.get("kind"), old.get("source_object")) != (new.get("kind"), new.get("source_object")):
                continue
            distance = _pair_distance(old, new)
            if distance is not None:
                candidates.append((distance, left_id, right_id))
    return sorted(candidates)


def _assert_same(left, right):
    indexed = sorted(_geometric_candidates(left, right))
    assert indexed == _brute_force_candidates(left, right)
    return indexed


def _bound(value):
    return max(REL * abs(value), ABS)


def _near(rng, value):
    """A value at a chosen fraction of the tolerance bound away from ``value``."""

    fraction = rng.choice((0.0, 0.3, 0.999999, 1.0, 1.0 + 1e-9, 1.000001, 1.5, 3.0))
    return value + rng.choice((-1.0, 1.0)) * fraction * _bound(value)


_SHAPES = [
    ("center",),
    ("center", "axis", "diameter"),
    ("center", "normal"),
    ("center", "width"),
    ("diameter",),
    ("axis",),
    ("normal", "width"),
]


def _value(rng, magnitude):
    mode = rng.random()
    if mode < 0.15:
        return rng.choice((0.0, ABS, -ABS, 2 * ABS, 0.5 * ABS))
    if mode < 0.35:
        # On either side of a power of two, where the magnitude class changes.
        power = 2.0 ** rng.randrange(-3, 50)
        return rng.choice((1, -1)) * power * (1.0 + rng.choice((-1, 1)) * rng.choice((1e-12, 1e-7, 1e-6, 0.0)))
    if mode < 0.55:
        # On a cell boundary of some class.
        size = _cell_size(rng.randrange(0, 40))
        return rng.randrange(-50, 50) * size + rng.choice((0.0, 1e-12, -1e-12)) * size
    return rng.uniform(-magnitude, magnitude)


def _record(rng, record_id, magnitude):
    shape = rng.choice(_SHAPES)
    record = {
        "id": record_id,
        "kind": rng.choice(("cylindrical_hole", "planar_datum")),
        "source_object": rng.choice(("obj.a", "obj.b")),
    }
    for key in shape:
        if key in ("diameter", "width"):
            record[key] = abs(_value(rng, magnitude))
        else:
            record[key] = [_value(rng, magnitude) for _ in range(rng.choice((3, 3, 3, 2)))]
    return record


def _partner(rng, record, record_id):
    new = {key: value for key, value in record.items()}
    new["id"] = record_id
    for key in ("center", "normal", "axis", "diameter", "width"):
        if key not in new:
            continue
        if isinstance(new[key], list):
            values = [_near(rng, value) for value in new[key]]
            if key == "axis" and rng.random() < 0.5:
                values = [-value for value in values]
            new[key] = values
        else:
            new[key] = _near(rng, new[key])
    if rng.random() < 0.05:
        new["kind"] = "slot"
    return new


@pytest.mark.parametrize("seed", range(150))
def test_indexed_candidates_equal_the_full_scan(seed):
    rng = random.Random(seed)
    magnitude = rng.choice((1.0, 100.0, 1e5, 1e9, 1e15))
    left = {f"l{n}": _record(rng, f"l{n}", magnitude) for n in range(rng.randint(1, 60))}
    right = {}
    for n, record in enumerate(left.values()):
        for copy in range(rng.choice((0, 1, 1, 2))):
            right[f"r{n}_{copy}"] = _partner(rng, record, f"r{n}_{copy}")
    for n in range(rng.randint(0, 20)):
        right[f"x{n}"] = _record(rng, f"x{n}", magnitude)

    _assert_same(left, right)


@pytest.mark.parametrize("exponent", range(-22, 60))
def test_pairs_exactly_at_the_tolerance_bound_across_cell_and_class_edges(exponent):
    left, right = {}, {}
    n = 0
    for base in (2.0 ** exponent, -(2.0 ** exponent), _cell_size(max(exponent, 0)) * 7):
        for fraction in (0.999999, 1.0, 1.000001):
            for sign in (1.0, -1.0):
                other = base + sign * fraction * _bound(base)
                left[f"l{n}"] = {"id": f"l{n}", "kind": "k", "center": [base, other, base]}
                right[f"r{n}"] = {"id": f"r{n}", "kind": "k", "center": [other, base, other]}
                n += 1

    candidates = _assert_same(left, right)

    assert len(candidates) >= n // 3  # the boundary is exercised from both sides


@pytest.mark.parametrize("exponent", range(0, 60, 3))
def test_pair_straddling_a_power_of_two_at_the_tolerance_bound(exponent):
    # The left value sits just below 2**e (a cell boundary of its class, and
    # the top of the class); the right value is above 2**e (the next class),
    # as far away as the relative tolerance allows. Their difference exceeds
    # rel * 2**e, so a cell sized from the lower record's class alone would
    # put them two cells apart.
    low = 2.0**exponent * (1 - 1e-13)
    high = low / (1 - 0.9999999 * REL)
    left = {"l": {"id": "l", "kind": "k", "center": [low, 0.0, 0.0]}}
    right = {"r": {"id": "r", "kind": "k", "center": [high, 0.0, 0.0]}}

    assert len(_assert_same(left, right)) == 1
    assert len(_assert_same(right, left)) == 1


def test_coincident_records_pair_with_each_other():
    left = {f"l{n}": {"id": f"l{n}", "kind": "k", "center": [1e7, 5.0, 0.0], "diameter": 5.0} for n in range(8)}
    right = {f"r{n}": {"id": f"r{n}", "kind": "k", "center": [1e7 + 1.0, 5.0, 0.0], "diameter": 5.0} for n in range(8)}

    assert len(_assert_same(left, right)) == 64


def test_records_without_a_center_and_axes_up_to_sign():
    left = {
        "a": {"id": "a", "kind": "k", "axis": [0.0, 0.6, -0.8], "diameter": 5.0},
        "b": {"id": "b", "kind": "k", "diameter": 5.0},
        "c": {"id": "c", "kind": "k", "normal": [0.0, 0.0, 1.0]},
    }
    right = {
        "x": {"id": "x", "kind": "k", "axis": [0.0, -0.6, 0.8], "diameter": 5.0},
        "y": {"id": "y", "kind": "k", "diameter": 5.000001},
        "z": {"id": "z", "kind": "k", "normal": [0.0, 0.0, -1.0]},
        "w": {"id": "w", "kind": "k", "axis": [0.0, 0.6, 0.8], "diameter": 5.0},
    }

    assert [(lid, rid) for _, lid, rid in _assert_same(left, right)] == [("a", "x"), ("b", "y")]


def test_malformed_non_finite_and_unhashable_records():
    nan, inf = float("nan"), float("inf")
    left = {
        "a": {"id": "a", "kind": ["list", "kind"], "center": [1.0, 2.0, 3.0]},
        "b": {"id": "b", "kind": "k", "center": [nan, 2.0, 3.0]},
        "c": {"id": "c", "kind": "k", "center": [inf, 2.0, 3.0]},
        "d": {"id": "d", "kind": "k", "center": None},
        "e": {"id": "e", "kind": "k", "center": [], "diameter": 5.0},
        "f": {"id": "f", "kind": "k", "center": [True, 2.0, 3.0]},
        "g": {"id": "g", "kind": "k", "center": 4.0},
        "h": {"id": "h", "kind": ["another", "list"], "center": [1.0, 2.0, 3.0]},
    }
    right = {
        "p": {"id": "p", "kind": ["list", "kind"], "center": [1.0, 2.0, 3.0]},
        "q": {"id": "q", "kind": "k", "center": [nan, 2.0, 3.0]},
        "r": {"id": "r", "kind": "k", "center": [inf, 2.0, 3.0]},
        "s": {"id": "s", "kind": "k", "center": None},
        "t": {"id": "t", "kind": "k", "center": [4.0]},
        "u": {"id": "u", "kind": "k", "center": [1.0, 2.0, 3.0]},
    }

    assert [(lid, rid) for _, lid, rid in _assert_same(left, right)] == [("a", "p"), ("g", "t")]
