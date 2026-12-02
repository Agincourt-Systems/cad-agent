"""Slot ends are paired only with their own partner, in any order.

``inspector._slot_features`` pairs partial cylindrical faces greedily in face
order. These tests build the face descriptions directly, so they can put the
ends of two slots in an order where a wrong pair is tried first, and they
need no CAD kernel.
"""

from __future__ import annotations

from math import cos, radians, sin
from typing import Any

import pytest

from cadx.inspector import _slot_features

ANGLE = radians(35)
ALONG = [cos(ANGLE), sin(ANGLE), 0.0]  # slot length direction
ACROSS = [-sin(ANGLE), cos(ANGLE), 0.0]  # in-plane, across the slots


def _end(middle: list[float], sense: float, radius: float = 3.0, axis: list[float] | None = None, convex: bool = False) -> dict[str, Any]:
    """One half-cylinder end of a 22 mm slot centred on ``middle``: the
    arc's axis 8 mm from the middle along the slot (``sense`` +1 or -1),
    and its arc midpoint one radius further out."""

    axis_pos = [m + sense * 8.0 * a for m, a in zip(middle, ALONG, strict=True)]
    return {
        "center": [p + sense * radius * a for p, a in zip(axis_pos, ALONG, strict=True)],
        "axis": axis or [0.0, 0.0, 1.0],
        "axis_pos": axis_pos,
        "axis_index": 2,
        "radius": radius,
        "through": True,
        "convex": convex,
    }


def _middle(offset: float) -> list[float]:
    return [offset * a for a in ACROSS[:2]] + [2.0]


def _summary(slots: list[dict[str, Any]]) -> list[tuple]:
    return sorted((tuple(round(c, 6) for c in slot["center"]), round(slot["length"], 6), round(slot["width"], 6)) for slot in slots)


def test_wrong_pairs_tried_first_are_rejected():
    """Order: slot 1's minus end, slot 2's plus end (wrong pair: opposed but
    not level), slot 1's plus end, slot 2's minus end. Then slot 2's plus
    end skips the end already used and pairs with its own."""

    first, second = _middle(-12.0), _middle(12.0)
    ends = [_end(first, -1), _end(second, 1), _end(first, 1), _end(second, -1)]
    assert _summary(_slot_features(ends, "p")) == sorted(
        [(tuple(round(c, 6) for c in first), 22.0, 6.0), (tuple(round(c, 6) for c in second), 22.0, 6.0)]
    )


def test_ends_that_bulge_the_same_way_are_not_paired():
    """The two minus ends of two parallel slots are level and parallel, but
    both bulge the same way."""

    assert _slot_features([_end(_middle(-12.0), -1), _end(_middle(12.0), -1)], "p") == []


@pytest.mark.parametrize(
    "intruder",
    [
        {"radius": 5.0},
        {"axis": [1.0, 0.0, 0.0]},
        {"convex": True},
    ],
    ids=["other-radius", "other-axis", "convex"],
)
def test_an_end_that_differs_is_not_a_partner(intruder):
    """An end of another radius, on a non-parallel axis, or convex, placed
    where the partner would be, is passed over for the real partner."""

    middle = _middle(0.0)
    ends = [_end(middle, -1), _end(middle, 1, **intruder), _end(middle, 1)]
    assert _summary(_slot_features(ends, "p")) == [(tuple(round(c, 6) for c in middle), 22.0, 6.0)]


def test_concentric_arcs_are_not_a_slot():
    """Two arcs on one axis line (a hole split by a slit) have no direction
    between their axes."""

    arc = _end(_middle(0.0), -1)
    other = {**arc, "center": [2 * p - c for p, c in zip(arc["axis_pos"], arc["center"], strict=True)]}
    assert _slot_features([arc, other], "p") == []
