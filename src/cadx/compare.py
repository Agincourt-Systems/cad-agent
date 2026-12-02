"""Run-to-run comparison helpers.

Comparison gives agents a low-noise way to understand whether a code edit
changed the intended geometry. It reads each run's ``spatial.json`` (and
``checks.json`` when both runs have one) and reports what appeared,
disappeared, moved, or changed status. The output shape is ADR 0065 and the
README "Comparing runs" section.
"""

from __future__ import annotations

import json
from itertools import product
from math import floor, frexp, inf, isclose, isfinite
from pathlib import Path
from typing import Any

from cadx.files import read_json
from cadx.shared import require_vector3


# Two numbers are equal when math.isclose accepts them with these tolerances.
# Run units are mm, mm^2, mm^3, and the run's mass unit.
TOLERANCE = {"relative": 1e-6, "absolute": 1e-6}

# Per-object metrics differenced as ``right - left``. ``bbox.size`` comes first
# because it is the original (pre-ADR 0065) output.
_VECTOR_METRICS = (
    "bbox.size",
    "bbox.min",
    "bbox.max",
    "bbox.center",
    "mass_properties.center_of_mass",
    "placement.position",
    "placement.orientation",
)
_SCALAR_METRICS = (
    "mass_properties.volume",
    "mass_properties.area",
    "mass_properties.mass",
    "topology.solids",
    "topology.faces",
    "topology.edges",
    "topology.vertices",
)


def _object_index_by_id(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return objects keyed by their stable object id."""

    return {obj["id"]: obj for obj in spatial.get("objects", [])}


def _feature_index(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return features keyed by id; a record without an id cannot be paired."""

    return {
        feature["id"]: feature
        for feature in spatial.get("features", [])
        if isinstance(feature, dict) and "id" in feature
    }


def _vector_delta(left: Any, right: Any, name: str) -> list[float]:
    """Return ``right - left`` for two 3-vectors read from ``spatial.json``.

    ``name`` (``"<object id> <metric>"``) names the field when either side is
    not a 3-vector; ``ValueError`` then fails the comparison (ADR 0072).
    Valid values are subtracted as given, so integer inputs stay integers.
    """

    require_vector3(left, f"{name} (left run)")
    require_vector3(right, f"{name} (right run)")
    return [right_value - left_value for left_value, right_value in zip(left, right, strict=True)]


def _non_finite(value: Any) -> bool:
    """True for a NaN or infinite float (JSON ``NaN``, ``Infinity``, ``-Infinity``)."""

    return isinstance(value, float) and not isfinite(value)


def _strict_json(value: Any) -> Any:
    """``value`` with every non-finite float replaced by its JSON spelling.

    Python's ``json`` reads ``NaN`` and ``Infinity`` from a run's files but
    they are not JSON, so a reported value spells them as the strings
    ``"NaN"``, ``"Infinity"``, ``"-Infinity"`` and the report stays strict
    JSON. Finite values are returned equal, so other output is unchanged.
    """

    if _non_finite(value):
        return "NaN" if value != value else ("Infinity" if value > 0 else "-Infinity")
    if isinstance(value, list):
        return [_strict_json(item) for item in value]
    if isinstance(value, dict):
        return {key: _strict_json(item) for key, item in value.items()}
    return value


def _same(left: Any, right: Any) -> bool:
    """Structural equality with numbers compared within ``TOLERANCE``.

    A NaN or infinite number is not a measurement, so it is never the same
    as anything, itself included: a field holding one is always reported.
    """

    # bool is an int subclass; a flag that became a number is a change.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if _non_finite(left) or _non_finite(right):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return isclose(left, right, rel_tol=TOLERANCE["relative"], abs_tol=TOLERANCE["absolute"])
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right, strict=True))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same(left[key], right[key]) for key in left)
    return left == right


def _metric(obj: dict[str, Any], name: str, side: str) -> Any:
    """Return one dotted metric of a spatial object, or ``None`` when absent.

    ``side`` (``"left"`` or ``"right"``) only names the run in an error.
    """

    if name == "bbox.center":
        bbox = obj.get("bbox") or {}
        if "min" not in bbox or "max" not in bbox:
            return None
        require_vector3(bbox["min"], f"{obj.get('id')} bbox.min ({side} run)")
        require_vector3(bbox["max"], f"{obj.get('id')} bbox.max ({side} run)")
        return [(low + high) / 2.0 for low, high in zip(bbox["min"], bbox["max"], strict=True)]
    section, key = name.split(".", 1)
    return (obj.get(section) or {}).get(key)


def _require_scalar(value: Any, name: str) -> None:
    """Raise ``ValueError`` naming ``name`` unless ``value`` is a finite number.

    A delta of NaN or infinity means nothing and is not JSON; the vector
    metrics are held to the same rule by ``require_vector3`` (ADR 0072).
    """

    if not _is_number(value) or _non_finite(value):
        raise ValueError(f"{name} must be a finite number; got {value!r}")


def _compare_object(left: dict[str, Any], right: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return ``(deltas, changed)`` for one object present in both runs.

    Raises ``ValueError`` naming the object, metric, and run when a metric
    present on both sides is not three finite numbers (a vector) or one
    finite number (a scalar).
    """

    deltas: dict[str, Any] = {}
    one_sided: list[str] = []
    changed = False
    for name in _VECTOR_METRICS + _SCALAR_METRICS:
        left_value, right_value = _metric(left, name, "left"), _metric(right, name, "right")
        if left_value is None and right_value is None:
            continue
        if left_value is None or right_value is None:
            one_sided.append(name)
            continue
        if name in _VECTOR_METRICS:
            deltas[name] = _vector_delta(left_value, right_value, f"{left.get('id')} {name}")
        else:
            _require_scalar(left_value, f"{left.get('id')} {name} (left run)")
            _require_scalar(right_value, f"{right.get('id')} {name} (right run)")
            deltas[name] = right_value - left_value
        changed = changed or not _same(left_value, right_value)
    if one_sided:
        deltas["one_sided"] = sorted(one_sided)
    return deltas, changed or bool(one_sided)


# Facts that say where a feature is and how big it is across (ADR 0071). Two
# detected features of one kind on one object are the same feature when these
# agree within TOLERANCE. ``axis`` is a line direction whose sign the inspector
# does not fix; ``normal`` is an outward face normal, so its sign matters.
_LOCATING_VECTORS = ("center", "normal")
_LOCATING_LINES = ("axis",)
_LOCATING_SIZES = ("diameter", "width")
_LOCATING_FACTS = _LOCATING_VECTORS + _LOCATING_LINES + _LOCATING_SIZES


def _detection_numbered(feature: dict[str, Any]) -> bool:
    """True when the id was numbered by detection order, so it is not stable.

    Both tests are needed: an author can publish a ``feat.auto_`` id, or pass
    ``detected=True``, but only the inspector does both (ADR 0071).
    """

    return feature.get("detected") is True and str(feature["id"]).startswith("feat.auto_")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numbers(value: Any) -> list[float] | None:
    """A locating fact as a list of numbers, or ``None`` when it is not one."""

    values = value if isinstance(value, list) else [value]
    return values if values and all(_is_number(item) for item in values) else None


def _tolerance_ratio(left: list[float], right: list[float]) -> float:
    """Largest ``|a - b|`` over its ``math.isclose`` bound; at most 1 means equal.

    A NaN or infinite component gives ``inf``: it agrees with nothing. (Left
    to the arithmetic, ``max(0.0, nan)`` is 0, so a NaN agreed with anything.)
    """

    worst = 0.0
    for a, b in zip(left, right, strict=True):
        if _non_finite(a) or _non_finite(b):
            return inf
        bound = max(TOLERANCE["relative"] * max(abs(a), abs(b)), TOLERANCE["absolute"])
        worst = max(worst, abs(a - b) / bound)
    return worst


def _pair_distance(
    left: dict[str, Any], right: dict[str, Any], keys: tuple[str, ...] = _LOCATING_FACTS
) -> float | None:
    """Distance between two located features, or ``None`` when they cannot pair.

    The distance is in units of the compare tolerance, so a pair is a candidate
    exactly when every fact in ``keys`` would compare as equal.
    """

    worst = 0.0
    for key in keys:
        if key not in left and key not in right:
            continue
        old, new = _numbers(left.get(key)), _numbers(right.get(key))
        if old is None or new is None or len(old) != len(new):
            return None
        ratio = _tolerance_ratio(old, new)
        if key in _LOCATING_LINES:
            ratio = min(ratio, _tolerance_ratio(old, [-value for value in new]))
        worst = max(worst, ratio)
    return worst if worst <= 1.0 else None


def _same_fact(key: str, left: Any, right: Any, line_sign_free: bool) -> bool:
    if line_sign_free and key in _LOCATING_LINES:
        old, new = _numbers(left), _numbers(right)
        if old is not None and new is not None and len(old) == len(new):
            return _tolerance_ratio(old, [-value for value in new]) <= 1.0 or _same(left, right)
    return _same(left, right)


def _changed_fields(old: dict[str, Any], new: dict[str, Any], detected_pair: bool) -> dict[str, Any]:
    """Fields that differ, as ``{field: {"left", "right"}}``.

    A pair of detection-numbered records (either pass) does not compare ``id``
    (a renumbering is not a change) and compares a line direction up to sign,
    because the inspector does not fix the sign of a cylinder axis.
    """

    skip = {"id"} if detected_pair else set()
    return {
        key: {"left": _strict_json(old.get(key)), "right": _strict_json(new.get(key))}
        for key in sorted((old.keys() | new.keys()) - skip)
        if key not in old or key not in new or not _same_fact(key, old[key], new[key], detected_pair)
    }


# Pass one compares only records whose locating facts are all within the
# tolerance of each other, so it looks them up in a hash grid instead of
# comparing every left record with every right one. The grid is keyed on the
# first ``_INDEX_DIMENSIONS`` components of the locating facts (the center
# first); ``_pair_distance`` then decides each pair found, so the index only
# has to return a superset of the candidates.
_INDEX_DIMENSIONS = 3


def _locating_key(feature: dict[str, Any]) -> tuple[tuple[tuple[str, int], ...], list[float]] | None:
    """The record's locating signature and index point, or ``None``.

    The signature names each locating fact present and its length; two
    records can be candidates only when their signatures are equal, because a
    fact present on one side only, or of another length, makes
    ``_pair_distance`` reject the pair. ``None`` means the record can pair
    with nothing: a fact is not numbers, or not finite. The point holds the
    first components of the facts, a line direction (``axis``) by absolute
    value, since it is compared up to sign.
    """

    signature: list[tuple[str, int]] = []
    point: list[float] = []
    for key in _LOCATING_FACTS:
        if key not in feature:
            continue
        values = _numbers(feature[key])
        if values is None or any(_non_finite(value) for value in values):
            return None
        signature.append((key, len(values)))
        point.extend([abs(value) for value in values] if key in _LOCATING_LINES else values)
    return tuple(signature), point[:_INDEX_DIMENSIONS]


def _magnitude_class(point: list[float]) -> int:
    """``e`` such that the point's largest component lies in ``[2**(e-1), 2**e)``; 0 below 1."""

    return max(frexp(max(abs(value) for value in point))[1], 0)


def _cell_size(magnitude_class: int) -> float:
    """Grid cell size for one magnitude class.

    The ``math.isclose`` bound grows with the values, so the cell does too.
    Two records within the tolerance are at most one class apart, and when
    the indexed record is in class ``e`` (below ``2**e``) the other is below
    ``2**e / (1 - rel)``, since their largest components differ by at most
    ``rel`` times the larger. Their components therefore differ by at most
    ``max(rel * 2**e / (1 - rel), abs)``, and the query point falls in the
    indexed record's cell or a neighbour. The factor 1.001 keeps rounding in
    the division from moving a boundary pair two cells apart.
    """

    relative, absolute = TOLERANCE["relative"], TOLERANCE["absolute"]
    return max(absolute, relative * 2.0**magnitude_class / (1.0 - relative)) * 1.001


def _cell(point: list[float], size: float) -> tuple[int, ...]:
    return tuple(floor(value / size) for value in point)


def _geometric_candidates(
    left: dict[str, dict[str, Any]], right: dict[str, dict[str, Any]]
) -> list[tuple[float, str, str]]:
    """Every ``(distance, left id, right id)`` with a pass-one distance.

    The same set as comparing every left record with every right record of
    the same kind and object, found through a hash grid per
    ``(kind, source_object, signature)`` and magnitude class: each left record
    looks in its own class and the two adjacent ones, in the 3**d cells
    around its point.
    """

    # Group keys come from JSON and may be unhashable (a list); those are
    # matched with ``==`` in a list, as ``_displacement_pairs`` does.
    hashed: dict[Any, dict[int, dict[tuple[int, ...], list[str]]]] = {}
    unhashable: list[tuple[Any, dict[int, dict[tuple[int, ...], list[str]]]]] = []

    def classes_of(key: Any, create: bool) -> dict[int, dict[tuple[int, ...], list[str]]] | None:
        try:
            return hashed.setdefault(key, {}) if create else hashed.get(key)
        except TypeError:
            for other, classes in unhashable:
                if other == key:
                    return classes
            if not create:
                return None
            unhashable.append((key, {}))
            return unhashable[-1][1]

    for right_id, new in right.items():
        located = _locating_key(new)
        if located is None:
            continue
        signature, point = located
        classes = classes_of((new.get("kind"), new.get("source_object"), signature), True)
        assert classes is not None
        magnitude = _magnitude_class(point)
        classes.setdefault(magnitude, {}).setdefault(_cell(point, _cell_size(magnitude)), []).append(right_id)

    candidates: list[tuple[float, str, str]] = []
    for left_id, old in left.items():
        located = _locating_key(old)
        if located is None:
            continue
        signature, point = located
        classes = classes_of((old.get("kind"), old.get("source_object"), signature), False)
        if not classes:
            continue
        magnitude = _magnitude_class(point)
        for neighbour_class in (magnitude - 1, magnitude, magnitude + 1):
            cells = classes.get(neighbour_class)
            if cells is None:
                continue
            home = _cell(point, _cell_size(neighbour_class))
            for offset in product((-1, 0, 1), repeat=len(home)):
                for right_id in cells.get(tuple(c + o for c, o in zip(home, offset, strict=True)), ()):
                    distance = _pair_distance(old, right[right_id])
                    if distance is not None:
                        candidates.append((distance, left_id, right_id))
    return candidates


def _geometric_pairs(
    left: dict[str, dict[str, Any]], right: dict[str, dict[str, Any]]
) -> list[tuple[str, str]]:
    """Pair detection-numbered features by kind, object, and locating facts.

    Nearest candidate first; each record pairs at most once; equal distances
    break by left id, then right id, so the result does not depend on input
    order.
    """

    pairs: list[tuple[str, str]] = []
    used_left: set[str] = set()
    used_right: set[str] = set()
    for _, left_id, right_id in sorted(_geometric_candidates(left, right)):
        if left_id in used_left or right_id in used_right:
            continue
        used_left.add(left_id)
        used_right.add(right_id)
        pairs.append((left_id, right_id))
    return pairs


# Locating facts other than the position: two records whose shape agrees can
# be one feature moved (ADR 0080).
_SHAPE_FACTS = tuple(key for key in _LOCATING_FACTS if key != "center")


def _usable_center(feature: dict[str, Any]) -> list[float] | None:
    """The ``center`` as a non-empty list of finite numbers, or ``None``."""

    value = feature.get("center")
    if isinstance(value, list) and value and all(_is_number(item) and isfinite(item) for item in value):
        return value
    return None


def _exact_integers(vectors: list[list[float]]) -> list[list[int]]:
    """Scale every coordinate by one common power of two to an exact integer.

    Squared distances between the results are exact, so equal totals compare
    equal and ties do not depend on rounding (ADR 0080 point 3).
    """

    ratios = [[value.as_integer_ratio() for value in vector] for vector in vectors]
    # Every float denominator is a power of two; bit_length is its exponent + 1.
    shift = max((denominator.bit_length() for ratio in ratios for _, denominator in ratio), default=1)
    return [[numerator << (shift - denominator.bit_length()) for numerator, denominator in ratio] for ratio in ratios]


def _min_cost_assignment(cost: list[list[int]]) -> list[int]:
    """Exact minimum-cost assignment for a square matrix of integer costs.

    Returns the column assigned to each row. Hungarian algorithm (shortest
    augmenting paths with potentials): O(N^3) time, O(N^2) for the input.
    Each step takes the lowest column index among equal slacks, so the
    result is the same on every run.
    """

    size = len(cost)
    # Index 0 is a virtual column holding the row being inserted; rows and
    # columns are 1-based. Potentials stay integers: every slack is set from
    # an integer cost before it is used. Starting each column potential at
    # its column minimum is feasible and shortens the augmenting paths.
    row_potential: list[float] = [0] * (size + 1)
    column_potential: list[float] = [0] + [min(column) for column in zip(*cost, strict=True)]
    row_of_column = [0] * (size + 1)
    previous = [0] * (size + 1)
    for row in range(1, size + 1):
        row_of_column[0] = row
        column = 0
        slack: list[float] = [inf] * (size + 1)
        outside = list(range(1, size + 1))
        tree = [0]
        while True:
            current = row_of_column[column]
            costs, base = cost[current - 1], row_potential[current]
            delta, nearest = inf, 0
            for j in outside:
                reduced = costs[j - 1] - base - column_potential[j]
                if reduced < slack[j]:
                    slack[j] = reduced
                    previous[j] = column
                if slack[j] < delta:
                    delta, nearest = slack[j], j
            for j in tree:
                row_potential[row_of_column[j]] += delta
                column_potential[j] -= delta
            for j in outside:
                slack[j] -= delta
            column = nearest
            outside.remove(column)
            tree.append(column)
            if row_of_column[column] == 0:
                break
        while column:
            row_of_column[column] = row_of_column[previous[column]]
            column = previous[column]
    assignment = [0] * size
    for column in range(1, size + 1):
        assignment[row_of_column[column] - 1] = column - 1
    return assignment


# The largest assignment problem pass two solves (rows of the square matrix:
# left records plus right records minus shared ids). The solver is cubic in
# pure Python: about 1.5 s at 400 rows, 25 s at 1,000, and 200 s at 2,000. A
# larger group pairs by id, which is the ADR 0071 rule and the same result
# whenever detection order did not change (ADR 0080 addendum).
ASSIGNMENT_SIZE_LIMIT = 500


def _group_displacement_pairs(lefts: list[dict[str, Any]], rights: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Pass two for one (kind, source_object) group, records sorted by id.

    Makes as many pairs as there are ids on both sides, using only same-id
    pairs and same-shape pairs with usable centers, with the least total
    squared center displacement and then the most same-id pairs (ADR 0080
    points 1 to 4). A group over ``ASSIGNMENT_SIZE_LIMIT`` pairs by id alone.
    """

    shared_ids = {feature["id"] for feature in lefts} & {feature["id"] for feature in rights}
    k = len(shared_ids)
    if not k:
        return []
    n, m = len(lefts), len(rights)
    if n + m - k > ASSIGNMENT_SIZE_LIMIT:
        return [(feature_id, feature_id) for feature_id in sorted(shared_ids)]
    raw = [_usable_center(feature) for feature in lefts + rights]
    scaled = iter(_exact_integers([center for center in raw if center is not None]))
    centers: list[list[int] | None] = [None if center is None else next(scaled) for center in raw]
    left_centers, right_centers = centers[:n], centers[n:]
    if n == m == k and all(center is not None and len(center) == len(raw[0] or ()) for center in raw):
        # Shifting the right centers by the mean displacement changes every
        # complete assignment's cost by the same amount, so the optimum is
        # unchanged, and a rigidly moved group becomes coincident, which the
        # assignment solves without long augmenting paths. Scaled by n to
        # stay in integers.
        left_full = [center for center in left_centers if center is not None]
        right_full = [center for center in right_centers if center is not None]
        shift = [sum(column) for column in zip(*right_full, strict=True)]
        shift = [total - sum(column) for total, column in zip(shift, zip(*left_full, strict=True), strict=True)]
        left_centers = [[n * value + offset for value, offset in zip(c, shift, strict=True)] for c in left_full]
        right_centers = [[n * value for value in c] for c in right_full]

    shape_cache: dict[tuple[str, str], bool] = {}
    shape_keys = [json.dumps([[key, feature[key]] for key in _SHAPE_FACTS if key in feature]) for feature in lefts + rights]

    def same_shape(i: int, j: int) -> bool:
        key = (shape_keys[i], shape_keys[n + j])
        if key not in shape_cache:
            shape_cache[key] = _pair_distance(lefts[i], rights[j], _SHAPE_FACTS) is not None
        return shape_cache[key]

    size = n + m - k
    weight = size + 1  # more than the number of id mismatches in any assignment
    real: list[list[int | None]] = []
    for i, old in enumerate(lefts):
        row: list[int | None] = []
        for j, new in enumerate(rights):
            same_id = old["id"] == new["id"]
            a, b = left_centers[i], right_centers[j]
            located = a is not None and b is not None and len(a) == len(b)
            if not (same_id or (located and same_shape(i, j))):
                row.append(None)
                continue
            squared = 0  # a same-id pair without usable centers (point 3)
            if located and a is not None and b is not None:
                squared = sum((p - q) ** 2 for p, q in zip(a, b, strict=True))
            row.append(squared * weight + (0 if same_id else 1))
        real.append(row)
    # A forbidden cell costs more than any assignment without one; the id
    # pairing plus dummies is always such an assignment.
    forbidden = (max((cell for row in real for cell in row if cell is not None), default=0) + 1) * size + 1
    # Dummy columns absorb the n - k unpaired left records and dummy rows the
    # m - k unpaired right records; dummy to dummy is forbidden, so exactly k
    # real pairs remain.
    matrix = [[forbidden if cell is None else cell for cell in row] + [0] * (n - k) for row in real]
    matrix += [[0] * m + [forbidden] * (n - k) for _ in range(m - k)]
    assignment = _min_cost_assignment(matrix)
    return [(lefts[i]["id"], rights[assignment[i]]["id"]) for i in range(n) if assignment[i] < m]


def _displacement_pairs(
    left: dict[str, dict[str, Any]], right: dict[str, dict[str, Any]]
) -> list[tuple[str, str]]:
    """Pass two (ADR 0080) over every (kind, source_object) group."""

    # Group keys are compared with ``==`` (as ADR 0071 did), not hashed:
    # values come from JSON and may be lists.
    groups: list[tuple[Any, list[dict[str, Any]], list[dict[str, Any]]]] = []

    def members(feature: dict[str, Any], side: int) -> list[dict[str, Any]]:
        key = (feature.get("kind"), feature.get("source_object"))
        for group in groups:
            if group[0] == key:
                return group[side]
        groups.append((key, [], []))
        return groups[-1][side]

    for feature_id in sorted(left):
        members(left[feature_id], 1).append(left[feature_id])
    for feature_id in sorted(right):
        members(right[feature_id], 2).append(right[feature_id])
    return [pair for _, lefts, rights in groups for pair in _group_displacement_pairs(lefts, rights)]


def _compare_features(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Features added, removed, changed (per field), and renumbered (ADR 0071).

    Authored ids pair by id. Detection-numbered ids pair by geometry first, so
    a feature renumbered by an added hole is not reported as removed and
    added (``renumbered`` maps its left id to its right id); records left over
    then pair by least displacement (ADR 0080), so a moved feature is
    ``changed``. ``changed`` is keyed by the left id.
    """

    left_features, right_features = _feature_index(left), _feature_index(right)

    def by_geometry(feature: dict[str, Any]) -> bool:
        return _detection_numbered(feature) and any(key in feature for key in _LOCATING_FACTS)

    pairs: list[tuple[str, str, bool]] = [
        (feature_id, feature_id, False)
        for feature_id in left_features.keys() & right_features.keys()
        if not (by_geometry(left_features[feature_id]) and by_geometry(right_features[feature_id]))
    ]
    id_paired = {feature_id for feature_id, _, _ in pairs}
    left_detected = {k: v for k, v in left_features.items() if k not in id_paired and by_geometry(v)}
    right_detected = {k: v for k, v in right_features.items() if k not in id_paired and by_geometry(v)}
    # Pass one: geometry, which survives a renumbering.
    geometric = _geometric_pairs(left_detected, right_detected)
    pairs += [(left_id, right_id, True) for left_id, right_id in geometric]
    # Pass two: what moved. It makes as many pairs per group as same-id
    # pairing would, so it never reports more added or removed than id
    # pairing did, and picks them by least displacement (ADR 0080).
    paired_left = {left_id for left_id, _ in geometric}
    paired_right = {right_id for _, right_id in geometric}
    pairs += [
        (left_id, right_id, True)
        for left_id, right_id in _displacement_pairs(
            {k: v for k, v in left_detected.items() if k not in paired_left},
            {k: v for k, v in right_detected.items() if k not in paired_right},
        )
    ]

    changed: dict[str, dict[str, Any]] = {}
    renumbered: dict[str, str] = {}
    for left_id, right_id, detected_pair in sorted(pairs):
        fields = _changed_fields(left_features[left_id], right_features[right_id], detected_pair)
        if fields:
            changed[left_id] = fields
        if left_id != right_id:
            renumbered[left_id] = right_id
    paired_left = {left_id for left_id, _, _ in pairs}
    paired_right = {right_id for _, right_id, _ in pairs}
    return {
        "added": sorted(right_features.keys() - paired_right),
        "removed": sorted(left_features.keys() - paired_left),
        "changed": changed,
        "renumbered": renumbered,
    }


def _check_statuses(run_dir: Path) -> dict[str, Any] | None:
    """Map check id to status from ``checks.json``, or ``None`` when absent.

    ``checks`` is absent or a list. An entry that is not a record, or has no
    ``id``, cannot be paired and is skipped (``cadx evaluate`` never writes
    one). Ids are dict keys that are sorted together and become JSON object
    keys, so an id that is not a string is an error; so is an id used twice,
    because either status would hide the other. Raises ``ValueError`` naming
    the file and the key, as ``_read_spatial`` does.
    """

    path = run_dir / "checks.json"
    if not path.is_file():
        return None
    payload = read_json(path)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} is malformed: the top level is {_json_type(payload)}, not an object")
    checks = payload.get("checks", [])
    if not isinstance(checks, list):
        raise ValueError(f'{path} is malformed: "checks" is {_json_type(checks)}, not a list')
    statuses: dict[str, Any] = {}
    first_index: dict[str, int] = {}
    for index, check in enumerate(checks):
        if not (isinstance(check, dict) and "id" in check):
            continue
        check_id = check["id"]
        if not isinstance(check_id, str):
            raise ValueError(f'{path} is malformed: "checks"[{index}] has an "id" that is not a string')
        if check_id in first_index:
            raise ValueError(
                f'{path} is malformed: "checks"[{index}] repeats the id {check_id!r} '
                f'of "checks"[{first_index[check_id]}]'
            )
        first_index[check_id] = index
        statuses[check_id] = check.get("status")
    return statuses


def _same_status(left: Any, right: Any) -> bool:
    """Exact equality, except that a NaN or infinite status is never the same."""

    return not (_non_finite(left) or _non_finite(right)) and left == right


def _compare_checks(left_run_dir: Path, right_run_dir: Path) -> dict[str, Any] | None:
    left, right = _check_statuses(left_run_dir), _check_statuses(right_run_dir)
    if left is None or right is None:
        return None
    return {
        "changed": {
            check_id: {"left": _strict_json(left[check_id]), "right": _strict_json(right[check_id])}
            for check_id in sorted(left.keys() & right.keys())
            if not _same_status(left[check_id], right[check_id])
        },
        "added": sorted(right.keys() - left.keys()),
        "removed": sorted(left.keys() - right.keys()),
    }


def _json_type(value: Any) -> str:
    """The JSON name of a parsed value's type, for error messages."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a string"
    return "an object" if isinstance(value, dict) else "a list"


def _read_spatial(run_dir: Path) -> dict[str, Any]:
    """Read a run's ``spatial.json`` and check the shape compare relies on.

    ``objects`` and ``features`` are each absent or a list. Ids are dict keys
    and are sorted together, so an unhashable or non-string id cannot be
    compared. Every object needs a string ``id``. A feature entry that is not
    a record, or has no ``id``, is skipped as it always was (ADR 0065: it
    cannot be paired); one whose ``id`` is not a string is an error. Raises
    ``ValueError`` naming the file and the key.
    """

    path = run_dir / "spatial.json"
    if not path.is_file():
        raise ValueError(
            f"{run_dir} has no spatial.json; compare needs two completed runs "
            "(run `cadx run`, or `cadx inspect` to rewrite spatial.json)"
        )
    spatial = read_json(path)
    if not isinstance(spatial, dict):
        raise ValueError(f"{path} is malformed: the top level is {_json_type(spatial)}, not an object")
    for key in ("objects", "features"):
        records = spatial.get(key, [])
        if not isinstance(records, list):
            raise ValueError(f'{path} is malformed: "{key}" is {_json_type(records)}, not a list')
        for index, record in enumerate(records):
            skippable = key == "features" and not (isinstance(record, dict) and "id" in record)
            if not skippable and not (isinstance(record, dict) and isinstance(record.get("id"), str)):
                raise ValueError(f'{path} is malformed: "{key}"[{index}] is not an object with a string "id"')
    return spatial


def compare_runs(left_run_dir: Path, right_run_dir: Path) -> dict[str, Any]:
    """Compare two run directories that already contain ``spatial.json``.

    Returns a JSON-safe dict: ``status`` ``"ok"``, ``left`` and ``right`` (the
    paths as given), ``changes`` (objects added/removed, per-object deltas as
    ``right - left``, features added/removed/changed, and check status changes
    or ``None`` when either run has no ``checks.json``), and ``summary``
    (``identical``, the ``tolerance``, ``checks_compared``, and ``counts``).

    Raises ``ValueError`` naming the run directory when it has no
    ``spatial.json``; naming the object, metric, and run when a metric
    present on both sides is not three finite numbers (a vector, ADR 0072)
    or one finite number (a scalar); and naming the file and key when
    ``spatial.json`` or ``checks.json`` is malformed. A NaN or infinite
    value in a reported feature field or check status is spelled as a
    string (``_strict_json``), so the result serialises as strict JSON.
    """

    left = _read_spatial(left_run_dir)
    right = _read_spatial(right_run_dir)
    left_objects = _object_index_by_id(left)
    right_objects = _object_index_by_id(right)

    object_changes: dict[str, dict[str, Any]] = {}
    objects_changed = 0
    for object_id in sorted(left_objects.keys() & right_objects.keys()):
        deltas, changed = _compare_object(left_objects[object_id], right_objects[object_id])
        object_changes[object_id] = deltas
        objects_changed += changed

    objects_added = sorted(right_objects.keys() - left_objects.keys())
    objects_removed = sorted(left_objects.keys() - right_objects.keys())
    features = _compare_features(left, right)
    checks = _compare_checks(left_run_dir, right_run_dir)

    counts = {
        "objects_added": len(objects_added),
        "objects_removed": len(objects_removed),
        "objects_changed": objects_changed,
        "features_added": len(features["added"]),
        "features_removed": len(features["removed"]),
        "features_changed": len(features["changed"]),
        "checks_changed": len(checks["changed"]) if checks else 0,
        "checks_added": len(checks["added"]) if checks else 0,
        "checks_removed": len(checks["removed"]) if checks else 0,
    }
    return {
        "status": "ok",
        "left": str(left_run_dir),
        "right": str(right_run_dir),
        "changes": {
            "objects": object_changes,
            "objects_added": objects_added,
            "objects_removed": objects_removed,
            "features": features,
            "checks": checks,
        },
        "summary": {
            "identical": not any(counts.values()),
            "tolerance": dict(TOLERANCE),
            "checks_compared": checks is not None,
            "counts": counts,
        },
    }
