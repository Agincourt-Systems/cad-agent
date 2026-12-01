"""ADR 0066: the DFM hole rules measure holes, including blind holes, and not
bosses.

Before ADR 0066 every ``cylindrical_boss`` was treated as a hole by
``hole_to_edge``, ``min_web``, and ``hole_to_bend``, to compensate for blind
holes being detected as bosses. Detection now reports a blind hole as a
``cylindrical_hole`` with ``through: false``, so a real boss must not trip a
hole rule. The rule tests are kernel-free; the last test runs detection.
"""

from __future__ import annotations

import pytest

from cadx.dfm import evaluate_manufacturability


_PLATE = {"label": "plate", "bbox": {"min": [-40.0, -10.0, 0.0], "max": [40.0, 10.0, 4.0], "size": [80.0, 20.0, 4.0]}}
_BEND = {"id": "feat.bend", "kind": "bend", "source_object": "obj.plate", "line": [[0.0, -10.0], [0.0, 10.0]], "center": [0.0, 0.0, 0.0]}


def _cylinder(kind: str, feature_id: str, center: list[float]) -> dict:
    feature = {"id": feature_id, "kind": kind, "source_object": "obj.plate", "center": center, "axis": [0, 0, 1], "diameter": 2.0}
    if kind == "cylindrical_hole":
        feature.update(through=False, depth=3.0, convex=False)  # a blind hole
    else:
        feature.update(through=False, height=3.0, convex=True)
    return feature


# Each case places features that violate the rule when they are holes; the
# limit is the default factor times the 4 mm plate thickness.
_CASES = {
    "hole_to_edge": lambda kind: [_cylinder(kind, "feat.a", [-38.5, 0.0, 4.0])],
    "min_web": lambda kind: [_cylinder(kind, "feat.a", [0.0, 0.0, 4.0]), _cylinder(kind, "feat.b", [3.0, 0.0, 4.0])],
    "hole_to_bend": lambda kind: [_BEND, _cylinder(kind, "feat.a", [2.0, 0.0, 0.0])],
    "min_hole_diameter": lambda kind: [_cylinder(kind, "feat.a", [0.0, 0.0, 4.0])],
}


def _evaluate(rule: str, features: list[dict]) -> dict:
    spatial = {"objects": [_PLATE], "features": features}
    return evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": rule}]})


@pytest.mark.parametrize("rule", sorted(_CASES))
def test_blind_hole_is_measured_by_hole_rule(rule):
    result = _evaluate(rule, _CASES[rule]("cylindrical_hole"))

    assert result["status"] == "fail"
    assert result["violations"]
    assert all("feat.a" in violation["features"] for violation in result["violations"])


@pytest.mark.parametrize("rule", sorted(_CASES))
def test_boss_is_not_measured_by_hole_rule(rule):
    result = _evaluate(rule, _CASES[rule]("cylindrical_boss"))

    assert result["status"] == "pass"
    assert result["violations"] == []


@pytest.mark.kernel
def test_detected_blind_hole_near_edge_fails_and_boss_near_edge_passes():
    pytest.importorskip("build123d")
    from build123d import Box, Cylinder, Pos

    from cadx.inspector import _detected_topology_features

    block = Box(40, 40, 6)
    block -= Pos(-18, 0, 1) * Cylinder(radius=1, height=4)  # blind hole 1 mm from the -X edge
    block += Pos(18, 0, 4) * Cylinder(radius=1, height=2)  # boss 1 mm from the +X edge
    features = _detected_topology_features(block, "block")
    spatial = {
        "objects": [{"label": "block", "bbox": {"min": [-20, -20, -3], "max": [20, 20, 5], "size": [40, 40, 8]}}],
        "features": features,
    }

    result = evaluate_manufacturability(spatial, {"id": "edge", "rules": [{"rule": "hole_to_edge", "min": 2.0}]})

    [violation] = result["violations"]
    [hole] = [feature for feature in features if feature["id"] == violation["features"][0]]
    assert hole["kind"] == "cylindrical_hole"
    assert hole["center"][0] == pytest.approx(-18.0, abs=1e-6)
    assert violation["observed"] == pytest.approx(1.0, abs=1e-6)
