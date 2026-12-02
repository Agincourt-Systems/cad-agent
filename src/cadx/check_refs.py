"""Numeric clauses and spatial-fact resolution shared by the requirement checks.

Every check family reads ``spatial.json`` through these helpers, so a missing
object list or an unresolvable ``obj.<label>...`` path is reported the same
way by each check type. ADR 0076 records the module layout.
"""

from __future__ import annotations

from math import sqrt
from typing import Any

from cadx.shared import object_index


AXIS_INDEX = {"x": 0, "y": 1, "z": 2}


def _within_tolerance(observed: float, expected: float, tolerance: float) -> bool:
    """Compare numeric values using an absolute tolerance in model units."""

    return abs(observed - expected) <= tolerance


def numeric_expectation(check: dict[str, Any]) -> Any:
    """Return a compact expected value for check output.

    Existing exact checks keep the scalar `equals` value for backward
    compatibility. Range checks return only the supplied range boundaries.
    """

    if "equals" in check:
        return check["equals"]
    expected: dict[str, Any] = {}
    if "min" in check:
        expected["min"] = check["min"]
    if "max" in check:
        expected["max"] = check["max"]
    return expected


def numeric_status(observed: float, check: dict[str, Any]) -> bool:
    """Evaluate equals/min/max numeric clauses with optional tolerance.

    Each clause is optional here; validation (ADR 0060) guarantees a numeric
    check carries at least one, so a check never passes with nothing compared.
    """

    tolerance = float(check.get("tolerance", 0))
    if "equals" in check and not _within_tolerance(float(observed), float(check["equals"]), tolerance):
        return False
    if "min" in check and float(observed) < float(check["min"]) - tolerance:
        return False
    if "max" in check and float(observed) > float(check["max"]) + tolerance:
        return False
    return True


class SpatialFactsError(Exception):
    """``spatial.json`` has an object or feature list that is not a list.

    Deliberately not a ``ValueError``: the target and point resolvers catch
    ``ValueError`` to report a bad reference, and this error must reach
    :func:`cadx.evaluate._evaluate_check` with its own message.
    """


_LIST_NOUNS = {"objects": "object", "features": "feature"}


def spatial_list(spatial: dict[str, Any], key: str) -> list[Any]:
    """Return ``spatial[key]`` (``"objects"`` or ``"features"``).

    A missing key is an empty list (nothing published). Any other non-list
    value raises :class:`SpatialFactsError` naming ``spatial.json``.
    """

    value = spatial.get(key, [])
    if not isinstance(value, list):
        shown = "null" if value is None else type(value).__name__
        raise SpatialFactsError(f"spatial.json has no {_LIST_NOUNS[key]} list: {key!r} is {shown}")
    return value


def checked_object_index(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """:func:`cadx.shared.object_index` after checking the object list."""

    spatial_list(spatial, "objects")
    return object_index(spatial)


def resolve_dimension(spatial: dict[str, Any], target: str) -> Any:
    """Resolve target paths such as ``obj.plate.bbox.size.x``.

    The path grammar is deliberately small so agents can predict it. Object
    labels are addressed through ``obj.<label>`` and vector components may end
    in ``x``, ``y``, or ``z``.
    """

    parts = target.split(".")
    if len(parts) < 3 or parts[0] != "obj":
        raise ValueError(f"unsupported dimension target {target!r}")

    objects = checked_object_index(spatial)
    current: Any = objects[parts[1]]
    for part in parts[2:]:
        if isinstance(current, list) and part in AXIS_INDEX:
            current = current[AXIS_INDEX[part]]
        else:
            current = current[part]
    return current


def unit_vector(vector: list[float]) -> list[float]:
    """Return a unit vector, preserving the zero vector."""

    length = sqrt(sum(component * component for component in vector))
    if length == 0:
        return [0.0, 0.0, 0.0]
    return [component / length for component in vector]
