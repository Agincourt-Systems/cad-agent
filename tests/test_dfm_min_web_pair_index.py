"""``min_web`` finds its candidate pairs through a grid, not a full scan.

The rule tested every pair of holes on one object: 9.1 s at 2,025 holes (LOG
2026-12-03). It now tests only pairs whose centers are close enough to
violate. ``_pairwise_min_web`` below is the full scan the rule used before;
the rule must return exactly its list, in its order, on every input. The
inputs aim at the index's edges: holes on and around cell boundaries, deep
holes (a long reach widens the cutoff), near-parallel axes at the 1e-4
tolerance, publications and detections, slots, missing centers and spans,
several objects interleaved, negative and zero limits, and coordinates too
large for a grid. A run of 2,000 further cases of this generator (sizes to 250,
limits from -11 to 80 mm) found no difference (LOG 2026-12-03).
"""

from __future__ import annotations

import random
from functools import lru_cache
from math import cos, radians, sin

import pytest

from cadx import dfm
from cadx.dfm import evaluate_manufacturability


def _pairwise_min_web(rule, features, index, check, countersinks):
    """The rule as it was before the index: every same-object pair, in order."""

    relevant = [feature for feature in features if feature.get("kind") in dfm._EDGE_KINDS]
    ends = {}

    def end_of(position):
        if position not in ends:
            feature = relevant[position]
            thickness = dfm._stated_thickness(check, dfm._owning_object(index, feature))
            ends[position] = dfm._WebEnd(feature, countersinks, thickness)
        return ends[position]

    violations = []
    for i in range(len(relevant)):
        feature_a = relevant[i]
        source = feature_a.get("source_object")
        if source is None:
            continue
        for j in range(i + 1, len(relevant)):
            feature_b = relevant[j]
            if source != feature_b.get("source_object"):
                continue
            end_a, end_b = end_of(i), end_of(j)
            if end_a.center is None or end_b.center is None:
                continue
            limit = dfm._limit(rule, dfm._resolve_thickness(check, dfm._owning_object(index, feature_a)))
            gap = dfm._web_gap(end_a, end_b)
            if gap is None or limit is None:
                continue
            if gap < limit:
                ids = [feature_a["id"], feature_b["id"]]
                violations.append(dfm._violation(rule["rule"], ids, gap, limit, [end_a.note, end_b.note]))
    return violations


def _both(spatial, check):
    """Run the rule and the full scan on one check; return both violation lists."""

    features = spatial["features"]
    index = dfm.object_index(spatial)
    countersinks = dfm._countersinks(features)
    [rule] = check["rules"]
    indexed = dfm._rule_min_web(rule, features, index, check, countersinks)
    scanned = _pairwise_min_web(rule, features, index, check, countersinks)
    return indexed, scanned


def _axis(rng):
    """An axis: mostly Z, sometimes tilted a little (around the 1e-4 parallel
    tolerance, 0.81 degrees), sometimes another direction, sometimes absent."""

    mode = rng.random()
    if mode < 0.55:
        return [0.0, 0.0, rng.choice((1.0, -1.0))]
    if mode < 0.8:
        tilt = radians(rng.choice((0.2, 0.7, 0.8, 0.82, 0.9, 3.0)))
        turn = rng.uniform(0, 6.283)
        return [sin(tilt) * cos(turn), sin(tilt) * sin(turn), cos(tilt)]
    if mode < 0.9:
        return rng.choice(([1.0, 0.0, 0.0], [0.0, 2.0, 0.0], [0.0, 0.0, 0.0]))
    return None


def _feature(rng, n, source, extent, pitch):
    snapped = rng.random() < 0.5
    center = [
        (round(rng.uniform(0, extent) / pitch) * pitch if snapped else rng.uniform(0, extent)) for _ in range(2)
    ] + [rng.choice((0.0, 2.0, 5.0, rng.uniform(-30, 30)))]
    if rng.random() < 0.08:
        return {"id": f"feat.s{n}", "kind": "slot", "center": center, "axis": [1.0, 0.0, 0.0],
                "width": rng.uniform(1, 6), "length": rng.uniform(6, 20), "source_object": source}
    feature = {"id": f"feat.h{n}", "kind": "cylindrical_hole", "diameter": rng.choice((2.0, 4.0, 8.0, rng.uniform(1, 12))),
               "center": center, "source_object": source}
    axis = _axis(rng)
    if axis is not None:
        feature["axis"] = axis
    if rng.random() < 0.7:
        feature["detected"] = True
    kind = rng.random()
    if kind < 0.5:
        feature["through"] = True
        if rng.random() < 0.8:
            feature["length"] = rng.choice((2.0, 10.0, rng.uniform(1, 80)))
    elif kind < 0.8:
        feature["through"] = False
        feature["depth"] = rng.choice((1.5, 3.0, rng.uniform(1, 60)))
    if rng.random() < 0.03:
        del feature["center"]
    return feature


def _spatial(rng, count):
    extent = rng.choice((40.0, 150.0, 600.0))
    pitch = rng.choice((5.0, 10.0, 12.5))
    sources = ["obj.a"] * 6 + ["obj.b"] * 3 + [None]
    features = [_feature(rng, n, rng.choice(sources), extent, pitch) for n in range(count)]
    objects = [
        {"id": f"obj.{label}", "label": label, "bbox": {"min": [0, 0, 0], "max": [extent, extent, 10], "size": [extent, extent, 10]},
         **({"metadata": {"sheet": {"thickness": 3.0}}} if label == "b" else {})}
        for label in ("a", "b")
    ]
    return {"objects": objects, "features": features}


def _case(seed):
    rng = random.Random(seed)
    spatial = _spatial(rng, rng.choice((40, 90, 200)))
    rule = {"rule": "min_web", **rng.choice(({"min": 3.0}, {"min": 0.0}, {"min": -2.0}, {"min": 25.0}, {"factor": 1.0}, {}))}
    check = {"id": "dfm", "rules": [rule], **rng.choice(({}, {"thickness": 2.0}, {"thickness": 10.0}))}
    return spatial, check


@lru_cache(maxsize=None)
def _results(seed):
    return _both(*_case(seed))


@pytest.mark.parametrize("seed", range(40))
def test_the_indexed_rule_equals_the_full_scan(seed):
    indexed, scanned = _results(seed)

    assert indexed == scanned


def test_the_generated_cases_have_violations_to_compare():
    counts = [len(_results(seed)[1]) for seed in range(40)]

    assert sum(1 for count in counts if count) >= 30
    assert sum(counts) >= 2000


def test_holes_around_cell_boundaries_at_the_limit():
    """Pairs whose web is just under and just over the limit, placed so their
    centers straddle multiples of the cutoff in every direction."""

    features = []
    n = 0
    for base in (0.0, 9.0, 18.0, 27.0, -9.0, 1e3, 1e6):
        for gap in (2.999999, 3.0, 3.000001):
            for dx, dy in ((1, 0), (0, 1), (0.6, 0.8), (-1, 0)):
                first = [base - 1e-9, base + 1e-9, 5.0]
                second = [first[0] + dx * (4.0 + gap), first[1] + dy * (4.0 + gap), 5.0]
                for center in (first, second):
                    features.append({"id": f"feat.h{n}", "kind": "cylindrical_hole", "diameter": 4.0, "center": center,
                                     "axis": [0.0, 0.0, 1.0], "through": True, "length": 10.0, "detected": True,
                                     "source_object": "obj.a"})
                    n += 1
    spatial = {"objects": [{"id": "obj.a", "label": "a", "bbox": {"min": [0, 0, 0], "max": [1, 1, 1], "size": [1, 1, 1]}}],
               "features": features}

    indexed, scanned = _both(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": 3.0}]})

    assert indexed == scanned
    assert len(scanned) >= len(features) // 6


@pytest.mark.parametrize("scale", [1e13, 1e18, 1e300], ids=["1e13", "1e18", "1e300"])
def test_coordinates_too_large_for_a_grid_fall_back_to_the_full_scan(scale):
    rng = random.Random(7)
    features = [
        {"id": f"feat.h{n}", "kind": "cylindrical_hole", "diameter": 4.0, "through": True, "source_object": "obj.a",
         "center": [scale + rng.choice((0.0, scale * 1e-15)), rng.uniform(0, 30), 0.0]}
        for n in range(60)
    ]
    spatial = {"objects": [{"id": "obj.a", "label": "a", "bbox": {"min": [0, 0, 0], "max": [1, 1, 1], "size": [1, 1, 1]}}],
               "features": features}

    indexed, scanned = _both(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": 1.0}]})

    assert indexed == scanned and scanned


@pytest.mark.parametrize("source", [["obj.a"], {"label": "a"}], ids=["list", "mapping"])
def test_features_with_an_unhashable_source_still_pair_by_equality(source):
    features = [
        {"id": f"feat.h{n}", "kind": "cylindrical_hole", "diameter": 4.0, "center": [5.0 * n, 0.0, 0.0],
         "source_object": type(source)(source)}
        for n in range(3)
    ]

    indexed, scanned = _both({"objects": [], "features": features}, {"id": "dfm", "rules": [{"rule": "min_web", "min": 2.0}]})

    assert indexed == scanned
    assert [violation["features"] for violation in indexed] == [["feat.h0", "feat.h1"], ["feat.h1", "feat.h2"]]


def test_a_malformed_center_far_from_every_hole_still_fails_the_check():
    """The index must not skip validation of a feature it never pairs."""

    features = [
        {"id": f"feat.h{n}", "kind": "cylindrical_hole", "diameter": 4.0, "center": [20.0 * n, 0.0, 0.0],
         "source_object": "obj.a"}
        for n in range(50)
    ]
    features[37]["center"] = [1e6, 2.0]
    spatial = {"objects": [], "features": features}

    with pytest.raises(ValueError, match="feat.h37"):
        evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": 2.0}]})


def test_a_plate_of_1600_holes_tests_a_small_share_of_its_pairs(monkeypatch):
    """The cost property: 1,600 holes have 1,279,200 pairs; the grid leaves
    under 3 % of them for the exact test and still finds the one close pair."""

    features = [
        {"id": f"feat.h{row}_{column}", "kind": "cylindrical_hole", "diameter": 4.0,
         "center": [10.0 * column, 10.0 * row + (0.5 if (row, column) == (3, 3) else 0.0), 5.0],
         "axis": [0.0, 0.0, 1.0], "through": True, "length": 10.0, "detected": True, "source_object": "obj.a"}
        for row in range(40)
        for column in range(40)
    ]
    spatial = {"objects": [{"id": "obj.a", "label": "a", "bbox": {"min": [0, 0, 0], "max": [400, 400, 10], "size": [400, 400, 10]}}],
               "features": features}
    check = {"id": "dfm", "rules": [{"rule": "min_web", "min": 6.0}]}
    calls = 0
    exact = dfm._web_gap

    def counting(end_a, end_b):
        nonlocal calls
        calls += 1
        return exact(end_a, end_b)

    monkeypatch.setattr(dfm, "_web_gap", counting)
    indexed = dfm._rule_min_web(check["rules"][0], features, dfm.object_index(spatial), check, {})

    assert [violation["features"] for violation in indexed] == [["feat.h3_3", "feat.h4_3"]]
    assert indexed[0]["observed"] == pytest.approx(5.5)
    assert calls < 0.03 * 1600 * 1599 / 2
