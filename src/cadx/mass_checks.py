"""Checks on centers of mass: ``center_of_mass`` and ``stability``.

The mass properties themselves are computed at run time (``cadx.mass``); these
checks only judge the values recorded in ``spatial.json``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import atan2, degrees, isfinite, sqrt
from numbers import Real
from typing import Any

from cadx.check_refs import resolve_dimension
from cadx.shared import point_segment_distance, require_vector3


def _finite_number(value: Any, name: str) -> float:
    """Return a scalar check input as a float, or raise ``ValueError`` naming it.

    A record must hold only finite numbers, since agents parse ``checks.json``
    with strict JSON parsers (LOG 2026-12-01, C2). Requirement validation
    (ADR 0060) accepts YAML ``.inf`` and ``.nan`` as numbers, so this rejects
    them, and also booleans and non-numbers when a check is built in code.
    """

    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a finite number: {value!r} is not a number")
    if not isfinite(value):
        raise ValueError(f"{name} must be a finite number: {value!r} is not finite")
    return float(value)


def _support_point(value: Any, name: str) -> list[float]:
    """Return one support point as ``[x, y]`` floats, or raise ``ValueError``.

    The ADR 0072 rule for a 2D point: exactly two finite real numbers. A third
    component (a z) would otherwise be ignored and a string coerced by
    ``float``.
    """

    def reject(reason: str) -> ValueError:
        return ValueError(f"{name} must be 2 finite numbers [x, y]: {reason}; got {value!r}")

    if not isinstance(value, Iterable) or isinstance(value, (str, bytes, Mapping)):
        raise reject("not a sequence")
    components = list(value)
    if len(components) != 2:
        raise reject(f"{len(components)} components")
    for component in components:
        if isinstance(component, bool) or not isinstance(component, Real):
            raise reject(f"{component!r} is not a number")
        if not isfinite(component):
            raise reject(f"{component!r} is not finite")
    return [float(components[0]), float(components[1])]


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
        value = assembly["center_of_mass"]
        name = "spatial.json assembly center_of_mass"
    else:
        try:
            value = resolve_dimension(spatial, target)
        except (KeyError, ValueError, IndexError, TypeError) as exc:
            # The same failure set object_checks._resolve_dimension_or_error
            # guards: a path can also index into a scalar (TypeError) or past a
            # vector (IndexError).
            return None, f"could not resolve center of mass target {target!r}: {exc}"
        name = f"center of mass target {target!r}"
    # ADR 0072: a short, long, boolean, string, or non-finite vector is named,
    # never truncated or coerced.
    try:
        return require_vector3(value, name), None
    except ValueError as exc:
        return None, str(exc)


def check_center_of_mass(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Assert a center of mass against a target point or an axis-aligned region."""

    tolerance = check.get("tolerance", 0)
    _finite_number(tolerance, "center_of_mass tolerance")
    observed, error = _resolve_center_of_mass(spatial, check.get("target", "assembly"))
    if error is not None:
        return {"id": check["id"], "type": "center_of_mass", "status": "fail", "error": error, "tolerance": tolerance}
    assert observed is not None  # _resolve_center_of_mass returns exactly one of (value, error)

    if "region" in check:
        region = check["region"]
        low = require_vector3(region["min"], "center_of_mass region.min")
        high = require_vector3(region["max"], "center_of_mass region.max")
        passed = all(low[axis] <= observed[axis] <= high[axis] for axis in range(3))
        expected: Any = region
    else:
        expected = require_vector3(check["expected"], "center_of_mass expected")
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
    ``polygon`` must not be empty; :func:`check_stability` fails that case first.
    """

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

    support = [_support_point(point, f"stability support[{index}]") for index, point in enumerate(check["support"])]
    min_margin = _finite_number(check.get("min_margin", 0.0), "stability min_margin")
    com_height = check.get("com_height")
    if com_height is not None:
        com_height = _finite_number(com_height, "stability com_height")
    if "min_tip_angle_deg" in check:
        _finite_number(check["min_tip_angle_deg"], "stability min_tip_angle_deg")

    observed_com, error = _resolve_center_of_mass(spatial, check.get("target", "assembly"))
    if error is not None:
        return {"id": check["id"], "type": "stability", "status": "fail", "error": error}
    assert observed_com is not None  # _resolve_center_of_mass returns exactly one of (value, error)

    point = [observed_com[0], observed_com[1]]
    if not support:
        # _signed_margin would give -inf, which strict JSON parsers reject.
        return {
            "id": check["id"],
            "type": "stability",
            "status": "fail",
            "observed": point,
            "support": [],
            "error": "'support' lists no points, so there is no support polygon",
        }
    hull = _convex_hull(support)
    margin = _signed_margin(point, hull)
    if not isfinite(margin):
        # Finite coordinates near the float limit can overflow the distance.
        raise ValueError(
            f"stability margin is not finite ({margin!r}); support or center of mass coordinates are too large"
        )
    passed = margin >= min_margin

    result: dict[str, Any] = {
        "id": check["id"],
        "type": "stability",
        "observed": point,
        "margin": margin,
        "support": hull,
    }
    if com_height is not None and com_height > 0:
        tip_angle_deg = degrees(atan2(margin, com_height))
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
