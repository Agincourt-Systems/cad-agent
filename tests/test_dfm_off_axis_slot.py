"""``hole_to_edge`` sizes a slot that does not run along X, Y, or Z.

Feature detection now reports an obround slot in any pose, with ``axis`` the
unit elongation direction (LOG 2026-12-02, D15). ``dfm._half_extent_along``
took ``length / 2`` along the dominant axis of that vector and ``width / 2``
along the others, which is right only for a slot along a principal axis. A
diagonal slot reaches further toward both edges than its width, so the rule
passed slots that run almost into an edge. The extent of an obround along a
direction at angle t to its length is ``(length - width) / 2 * |cos t| +
width / 2``.

The first tests use synthetic ``spatial.json`` dictionaries; the last runs a
real plate with a diagonal slot through detection and the rule.
"""

from __future__ import annotations

from math import cos, radians, sin, sqrt

import pytest

from cadx.dfm import evaluate_manufacturability


# 100 x 40 x 2 plate; thickness axis z.
PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [100, 40, 2], "size": [100, 40, 2]}}


def _slot(center: list[float], axis: list[float], length: float = 30.0, width: float = 6.0) -> dict:
    return {
        "id": "feat.slot",
        "kind": "slot",
        "center": center,
        "axis": axis,
        "length": length,
        "width": width,
        "through": True,
        "source_object": "obj.plate",
    }


def _edge(slot: dict, minimum: float) -> dict:
    spatial = {"objects": [PLATE], "features": [slot]}
    return evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "hole_to_edge", "min": minimum}]})


def test_diagonal_slot_is_measured_at_its_true_reach():
    # Centre 13 mm from the y = 0 edge. At 45 degrees the slot reaches
    # 12 * sin(45) + 3 = 11.485 mm toward it, leaving 1.515 mm; reading the
    # extent as width / 2 left 10 mm and passed.
    slot = _slot([50.0, 13.0, 1.0], [sqrt(0.5), sqrt(0.5), 0.0])

    result = _edge(slot, 4.0)

    assert result["status"] == "fail"
    assert result["violations"][0]["features"] == ["feat.slot"]
    assert result["violations"][0]["observed"] == pytest.approx(13.0 - (12.0 * sqrt(0.5) + 3.0), abs=1e-9)


@pytest.mark.parametrize("angle", [20.0, 35.0, 70.0, 110.0, 200.0])
def test_reach_follows_the_slot_direction(angle):
    slot = _slot([50.0, 20.0, 1.0], [cos(radians(angle)), sin(radians(angle)), 0.0])
    toward_y = 12.0 * abs(sin(radians(angle))) + 3.0

    result = _edge(slot, 50.0)  # a limit nothing meets, so the clearance is reported

    assert result["violations"][0]["observed"] == pytest.approx(20.0 - toward_y, abs=1e-9)


def test_slot_tilted_out_of_the_plate_plane_uses_its_in_plane_component():
    # A direction with a z component (a slot on a tilted part) reaches
    # 12 * |u_y| + 3 toward the y edges.
    axis = [0.6, 0.0, 0.8]
    slot = _slot([50.0, 20.0, 1.0], axis)

    result = _edge(slot, 50.0)

    assert result["violations"][0]["observed"] == pytest.approx(20.0 - 3.0, abs=1e-9)


@pytest.mark.parametrize(
    ("axis", "expected"),
    [([1.0, 0.0, 0.0], 20.0 - 3.0), ([-1.0, 0.0, 0.0], 20.0 - 3.0), ([0.0, 1.0, 0.0], 20.0 - 15.0)],
)
def test_principal_axis_slot_keeps_its_exact_clearance(axis, expected):
    # Exact equality: these records must not change in the last bit.
    result = _edge(_slot([50.0, 20.0, 1.0], axis), 50.0)

    assert result["violations"][0]["observed"] == expected


def test_slot_without_a_usable_axis_keeps_the_width_everywhere():
    slot = _slot([50.0, 20.0, 1.0], [0.0, 0.0, 0.0])

    assert _edge(slot, 50.0)["violations"][0]["observed"] == 20.0 - 3.0


@pytest.mark.kernel
def test_real_diagonal_slot_near_an_edge_fails_hole_to_edge():
    pytest.importorskip("build123d")
    from build123d import Box, Pos, Rot, SlotOverall, extrude

    from cadx.inspector import _detected_topology_features

    plate = Box(100, 40, 2)
    cutter = extrude(Pos(0, -7, -2) * Rot(0, 0, 45) * SlotOverall(30, 6), amount=4)
    part = plate - cutter
    slots = [f for f in _detected_topology_features(part, "plate") if f["kind"] == "slot"]
    assert len(slots) == 1
    assert slots[0]["length"] == pytest.approx(30.0, abs=1e-6)
    bbox = part.bounding_box()
    obj = {
        "id": "obj.plate",
        "label": "plate",
        "bbox": {"min": list(bbox.min), "max": list(bbox.max), "size": list(bbox.size)},
    }

    result = evaluate_manufacturability(
        {"objects": [obj], "features": slots}, {"id": "dfm", "rules": [{"rule": "hole_to_edge", "min": 4.0}]}
    )

    # Centre 13 mm from the y = -20 edge, reach 11.485 mm.
    assert result["status"] == "fail"
    assert result["violations"][0]["observed"] == pytest.approx(13.0 - (12.0 * sqrt(0.5) + 3.0), abs=1e-6)
