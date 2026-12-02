"""Countersinks find their bores through an index, with the pairwise answer.

``inspector._countersink_target`` checks one conical hole against every
detected bore of the part (ADR 0073). Run for every conical hole, that is
quadratic: about 0.06 s of the 0.1 s to detect a plate of 100 countersunk
holes (LOG.md, 2026-12-01, item D16). ``_countersink_targets`` looks up only
the bores with an end near each narrow end and must give the same answer as
the pairwise loop. These tests need no CAD kernel.
"""

from __future__ import annotations

from typing import Any

import cadx.inspector as inspector
from cadx.inspector import _countersink_target, _countersink_targets


def _bore(index: int, end: list[float], axis: list[float] | None = None, diameter: float = 6.0, length: float = 5.0) -> tuple[dict[str, Any], list[list[float]]]:
    axis = axis or [0.0, 0.0, 1.0]
    other = [e - length * a for e, a in zip(end, axis, strict=True)]
    return {"id": f"bore_{index}", "diameter": diameter, "axis": axis}, [end, other]


def _sink(narrow: list[float], axis: list[float] | None = None, diameter: float = 6.0) -> tuple[dict[str, Any], list[float]]:
    return {"diameter_minor": diameter, "axis": axis or [0.0, 0.0, 1.0]}, narrow


def test_index_gives_the_pairwise_answer():
    """Matches across a cell boundary, at the tolerance, a first bore that
    wins over a later one, a non-parallel bore, a different diameter, and a
    narrow end with no bore."""

    tolerance = inspector._COUNTERSINK_TOLERANCE
    bores = [
        _bore(0, [0.0, 0.0, 2.0], axis=[1.0, 0.0, 0.0]),  # right end, wrong axis
        _bore(1, [0.0, 0.0, 2.0], diameter=8.0),  # right end, wrong diameter
        _bore(2, [0.0, 0.0, 2.0 + 0.9 * tolerance]),  # matches, first
        _bore(3, [0.0, 0.0, 2.0]),  # matches, second
        _bore(4, [10.0 - 0.4 * tolerance, 0.0, 2.0]),  # across a cell boundary from its sink
        _bore(5, [20.0 + 1.01 * tolerance, 0.0, 2.0]),  # just out of tolerance
        _bore(6, [30.0, 0.0, -3.0]),  # matched by its other end
    ]
    sinks = [
        _sink([0.0, 0.0, 2.0]),
        _sink([10.0 + 0.4 * tolerance, 0.0, 2.0]),
        _sink([20.0, 0.0, 2.0]),
        _sink([30.0, 0.0, -8.0]),
        _sink([40.0, 0.0, 2.0]),
        _sink([0.0, 0.0, 2.0], axis=[0.0, 0.0, -1.0]),
    ]
    expected = [_countersink_target(sink, narrow, bores) for sink, narrow in sinks]
    assert expected == ["bore_2", "bore_4", None, "bore_6", None, "bore_2"]
    assert _countersink_targets(sinks, bores) == expected


def test_each_countersink_checks_only_nearby_bores(monkeypatch):
    """A 20 x 20 grid of countersunk holes: every countersink checks the one
    bore under it, not all 400."""

    calls = []
    original = inspector._axes_parallel

    def counted(axis_a: list[float], axis_b: list[float]) -> bool:
        calls.append(1)
        return original(axis_a, axis_b)

    monkeypatch.setattr(inspector, "_axes_parallel", counted)
    points = [[22.0 * i, 22.0 * j, 2.0] for i in range(20) for j in range(20)]
    bores = [_bore(index, point) for index, point in enumerate(points)]
    sinks = [_sink(point) for point in points]

    assert _countersink_targets(sinks, bores) == [f"bore_{index}" for index in range(400)]
    assert len(calls) == 400
