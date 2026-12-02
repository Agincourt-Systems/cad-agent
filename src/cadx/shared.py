"""Small helpers used by more than one cadx module (ADR 0067).

Each helper has exactly one definition here; modules import it rather than
keeping a private copy.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import isfinite, sqrt
from numbers import Real
from pathlib import Path
from typing import Any


def vector_from(value: Any) -> list[float]:
    """Convert build123d vector-like values into plain JSON numbers.

    For kernel values already known to be 3-vectors: a longer sequence is
    truncated and nothing is validated. Use :func:`require_vector3` for a
    vector that came from a user.
    """

    if isinstance(value, (list, tuple)):
        return [float(value[0]), float(value[1]), float(value[2])]
    return [float(value.X), float(value.Y), float(value.Z)]


def require_vector3(value: Any, name: str) -> list[float]:
    """Return a user-supplied 3-vector as ``[x, y, z]`` floats (ADR 0072).

    ``value`` is an object with ``X``, ``Y``, ``Z`` (a build123d ``Vector``) or
    any iterable except a string, bytes, or mapping (list, tuple, numpy
    array). ``name`` says which field it is, for example
    ``"object 'arm' placement position"``; it starts the error message.

    Raises ``ValueError`` naming the field, the reason, and the value received
    when ``value`` is not such an object, does not have exactly three
    components, or has a component that is a ``bool``, not a real number, NaN,
    or infinite. Units are the caller's (mm for positions).
    """

    def reject(reason: str) -> ValueError:
        return ValueError(f"{name} must be 3 finite numbers [x, y, z]: {reason}; got {value!r}")

    if all(hasattr(value, axis) for axis in ("X", "Y", "Z")):
        components = [value.X, value.Y, value.Z]
    elif isinstance(value, Iterable) and not isinstance(value, (str, bytes, Mapping)):
        components = list(value)
    else:
        raise reject("not a sequence")
    if len(components) != 3:
        raise reject(f"{len(components)} components")
    for component in components:
        # bool is an int subclass, so ``True`` would otherwise pass as 1.0.
        if isinstance(component, bool) or not isinstance(component, Real):
            raise reject(f"{component!r} is not a number")
        if not isfinite(component):
            raise reject(f"{component!r} is not finite")
    return vector_from(components)


def resolve_export_path(run_dir: Path, export_path: str) -> Path:
    """Resolve an export path recorded in ``diagnostics.json`` from this process.

    Older diagnostics may contain paths relative to the directory ``cadx run``
    was started in, such as ``artifacts/runs/0001/box.step``, while later
    commands are often given an absolute run directory. Returns the recorded
    path when it exists or is absolute; otherwise the file of the same name in
    ``run_dir``. Never raises and does not check that the result exists.
    """

    path = Path(export_path)
    if path.exists():
        return path
    if path.is_absolute():
        return path
    return run_dir / path.name


def require_finite(value: Any, name: str) -> float:
    """Return a scalar input as a float, or raise ``ValueError`` starting with ``name``.

    The scalar counterpart of :func:`require_vector3`: booleans (``float(True)``
    is 1), strings, and non-finite numbers are rejected. Requirement validation
    (ADR 0060) accepts YAML ``.inf`` and ``.nan`` as numbers, and a record that
    holds one is not strict JSON.
    """

    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a finite number: {value!r} is not a number")
    if not isfinite(value):
        raise ValueError(f"{name} must be a finite number: {value!r} is not finite")
    return float(value)


class SpatialFactsError(Exception):
    """``spatial.json`` has an object or feature list that is not a list, or
    a malformed entry in one (see :func:`spatial_list`).

    Deliberately not a ``ValueError``: the requirement checks' target and
    point resolvers catch ``ValueError`` to report a bad reference, and this
    error must reach :func:`cadx.evaluate._evaluate_check` with its own
    message. Outside the evaluator (``bom``, ``render``, ``shots``) it is an
    input error that ends the command.
    """


_LIST_NOUNS = {"objects": "object", "features": "feature"}


def spatial_list(spatial: dict[str, Any], key: str) -> list[Any]:
    """Return ``spatial[key]`` (``"objects"`` or ``"features"``).

    Every reader of these lists goes through here, so a hand-edited or
    truncated ``spatial.json`` fails with one message instead of a
    ``TypeError`` from iterating ``None`` or a loop over a string's
    characters. A missing key is an empty list (nothing published). Any other
    non-list value raises :class:`SpatialFactsError` naming ``spatial.json``.

    Each entry must be a mapping, and each object must carry a string
    ``label``: every object reader indexes or sorts by it. A feature needs no
    particular key here; ``compare`` and the feature checks skip one without
    an ``id``. A bad entry raises :class:`SpatialFactsError` naming the list
    and index, e.g. ``spatial.json objects[2] is null, not an object``.
    """

    value = spatial.get(key, [])
    if not isinstance(value, list):
        raise SpatialFactsError(f"spatial.json has no {_LIST_NOUNS[key]} list: {key!r} is {_json_type(value)}")
    seen = _VALIDATED.get(id(value))
    if seen is not None and seen[0] is value and seen[1] == len(value):
        return value
    _validate_entries(value, key)
    if len(_VALIDATED) >= _VALIDATED_LIMIT:
        del _VALIDATED[next(iter(_VALIDATED))]
    _VALIDATED[id(value)] = (value, len(value))
    return value


# Lists that passed _validate_entries, by id, with their length then. One
# evaluation calls spatial_list several times per check on the same loaded
# list; revalidating 8,000 features each time added about 10 % to
# `cadx evaluate`. Holding the list keeps its id from being reused while it
# is cached; the length check catches an append. Readers never replace an
# entry in place, which is the one change this cache would miss.
_VALIDATED: dict[int, tuple[list[Any], int]] = {}
_VALIDATED_LIMIT = 16


def _validate_entries(value: list[Any], key: str) -> None:
    """Raise :class:`SpatialFactsError` for the first malformed entry."""

    objects = key == "objects"
    for index, entry in enumerate(value):
        if not isinstance(entry, dict):
            raise SpatialFactsError(f"spatial.json {key}[{index}] is {_json_type(entry)}, not an object")
        if objects and not isinstance(entry.get("label"), str):
            if "label" not in entry:
                raise SpatialFactsError(f'spatial.json {key}[{index}] has no "label"')
            shown = _json_type(entry["label"])
            raise SpatialFactsError(f'spatial.json {key}[{index}] "label" is {shown}, not a string')


def _json_type(value: Any) -> str:
    """Name a decoded JSON value's type as the error messages show it."""

    return "null" if value is None else type(value).__name__


def object_index(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index the objects of a ``spatial.json`` payload by ``label``.

    Requirement target paths and DFM rules name objects by label. A later
    object with a repeated label replaces the earlier one. Raises
    :class:`SpatialFactsError` when the object list is not a list.
    """

    return {obj["label"]: obj for obj in spatial_list(spatial, "objects")}


def point_segment_distance(point: list[float], start: list[float], end: list[float]) -> float:
    """Shortest distance from a 2D point to a 2D line segment, in model units.

    Only the first two components of each argument are read. A zero-length
    segment is treated as the point ``start``.
    """

    px, py = point[0], point[1]
    ax, ay = start[0], start[1]
    bx, by = end[0], end[1]
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return sqrt((px - ax) ** 2 + (py - ay) ** 2)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    cx, cy = ax + t * dx, ay + t * dy
    return sqrt((px - cx) ** 2 + (py - cy) ** 2)
