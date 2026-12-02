"""Checks on centers of mass: ``center_of_mass`` and ``stability``.

The mass properties themselves are computed at run time (``cadx.mass``); these
checks only judge the values recorded in ``spatial.json``.
"""

from __future__ import annotations

from math import atan2, degrees, sqrt
from typing import Any

from cadx.check_refs import resolve_dimension
from cadx.shared import point_segment_distance


def _resolve_center_of_mass(spatial: dict[str, Any], target: str) -> tuple[list[float] | None, str | None]:
    """Resolve a center-of-mass target to a 3-vector, or an error message.

    ``target`` is either the literal ``"assembly"`` (the aggregate written by the
    inspector) or an object path such as
    ``obj.<label>.mass_properties.center_of_mass`` resolved through the existing
    dimension grammar.
    """

    if target == "assembly":
        assembly = spatial.get("assembly")
        if not assembly or "center_of_mass" not in assembly:
            return None, "no assembly center of mass available"
        return [float(component) for component in assembly["center_of_mass"]], None
    try:
        value = resolve_dimension(spatial, target)
    except (KeyError, ValueError, IndexError, TypeError) as exc:
        # The same failure set object_checks._resolve_dimension_or_error
        # guards: a path can also index into a scalar (TypeError) or past a
        # vector (IndexError).
        return None, f"could not resolve center of mass target {target!r}: {exc}"
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None, f"center of mass target {target!r} is not a 3-vector"
    return [float(component) for component in value], None


def check_center_of_mass(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Assert a center of mass against a target point or an axis-aligned region."""

    observed, error = _resolve_center_of_mass(spatial, check.get("target", "assembly"))
    tolerance = check.get("tolerance", 0)
    if error is not None:
        return {"id": check["id"], "type": "center_of_mass", "status": "fail", "error": error, "tolerance": tolerance}
    assert observed is not None  # _resolve_center_of_mass returns exactly one of (value, error)

    if "region" in check:
        region = check["region"]
        passed = all(region["min"][axis] <= observed[axis] <= region["max"][axis] for axis in range(3))
        expected: Any = region
    else:
        expected = [float(component) for component in check["expected"]]
        passed = all(abs(observed[axis] - expected[axis]) <= float(tolerance) for axis in range(3))

    return {
        "id": check["id"],
        "type": "center_of_mass",
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "tolerance": tolerance,
    }


def _convex_hull(points: list[list[float]]) -> list[list[float]]:
    """Monotone-chain convex hull of 2D points (counter-clockwise).

    Deterministic and tolerant of duplicate/collinear input. A support footprint
    is supplied unordered, so the hull both orders it and discards any concave
    indentation (conservative: it can only widen the base).
    """

    unique = sorted({(float(point[0]), float(point[1])) for point in points})
    if len(unique) <= 2:
        return [list(point) for point in unique]

    def cross(origin: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - origin[0]) * (b[1] - origin[1]) - (a[1] - origin[1]) * (b[0] - origin[0])

    lower: list[tuple[float, float]] = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return [list(point) for point in lower[:-1] + upper[:-1]]


def _point_in_polygon(point: list[float], polygon: list[list[float]]) -> bool:
    """Even-odd ray-cast test for a point inside a 2D polygon."""

    x, y = point[0], point[1]
    inside = False
    count = len(polygon)
    previous = count - 1
    for current in range(count):
        xi, yi = polygon[current]
        xj, yj = polygon[previous]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        previous = current
    return inside


def _signed_margin(point: list[float], polygon: list[list[float]]) -> float:
    """Signed distance from ``point`` to the polygon boundary, positive inside.

    A degenerate support (a single point or a line) cannot contain a projected
    center of mass, so the margin is the negative distance to it (always unstable).
    """

    if not polygon:
        return float("-inf")
    if len(polygon) == 1:
        return -sqrt((point[0] - polygon[0][0]) ** 2 + (point[1] - polygon[0][1]) ** 2)
    if len(polygon) == 2:
        return -point_segment_distance(point, polygon[0], polygon[1])
    distance = min(
        point_segment_distance(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )
    return distance if _point_in_polygon(point, polygon) else -distance


def check_stability(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Assert a center of mass projects inside its support polygon.

    The projected (x, y) center of mass must sit inside the convex hull of the
    support points by at least ``min_margin``. When ``com_height`` is supplied the
    worst-case tip angle ``atan2(margin, com_height)`` is reported and can be
    gated with ``min_tip_angle_deg``.
    """

    observed_com, error = _resolve_center_of_mass(spatial, check.get("target", "assembly"))
    if error is not None:
        return {"id": check["id"], "type": "stability", "status": "fail", "error": error}
    assert observed_com is not None  # _resolve_center_of_mass returns exactly one of (value, error)

    point = [observed_com[0], observed_com[1]]
    hull = _convex_hull(check["support"])
    margin = _signed_margin(point, hull)
    passed = margin >= float(check.get("min_margin", 0.0))

    result: dict[str, Any] = {
        "id": check["id"],
        "type": "stability",
        "observed": point,
        "margin": margin,
        "support": hull,
    }
    com_height = check.get("com_height")
    if com_height is not None and float(com_height) > 0:
        tip_angle_deg = degrees(atan2(margin, float(com_height)))
        result["tip_angle_deg"] = tip_angle_deg
        if "min_tip_angle_deg" in check:
            passed = passed and tip_angle_deg >= float(check["min_tip_angle_deg"])
    elif "min_tip_angle_deg" in check:
        # The tip angle is atan2(margin, com_height); without a positive height
        # the gate cannot be judged, and skipping it would pass it unexamined.
        passed = False
        result["error"] = "min_tip_angle_deg requires a positive 'com_height'"
    result["status"] = "pass" if passed else "fail"
    return result
