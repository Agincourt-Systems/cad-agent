"""Run-to-run comparison helpers.

Comparison gives agents a low-noise way to understand whether a code edit
changed the intended geometry. It reads each run's ``spatial.json`` (and
``checks.json`` when both runs have one) and reports what appeared,
disappeared, moved, or changed status. The output shape is ADR 0065 and the
README "Comparing runs" section.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from heapq import heappop, heappush, heapreplace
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


class _KdTree:
    """A static k-d tree over integer points (the right records' centers).

    ``members`` index ``points``. Leaves hold at most ``_LEAF`` points, or
    any number of coincident ones. Used by ``_SparseAssignment`` to find
    near neighbours and to prove that no far pair can improve the optimum.
    """

    _LEAF = 8

    def __init__(self, points: list[list[int] | None], members: list[int]) -> None:
        self.points = points
        self.low: list[list[int]] = []
        self.high: list[list[int]] = []
        self.children: list[tuple[int, int] | None] = []
        self.leaves: list[list[int]] = []
        self._build(members)

    def _point(self, member: int) -> list[int]:
        point = self.points[member]
        assert point is not None
        return point

    def _build(self, members: list[int]) -> int:
        node = len(self.low)
        coordinates = list(zip(*(self._point(member) for member in members), strict=True))
        low, high = [min(axis) for axis in coordinates], [max(axis) for axis in coordinates]
        self.low.append(low)
        self.high.append(high)
        self.children.append(None)
        self.leaves.append(members)
        axis = max(range(len(low)), key=lambda index: high[index] - low[index])
        if len(members) > self._LEAF and high[axis] > low[axis]:
            ordered = sorted(members, key=lambda member: (self._point(member)[axis], member))
            half = len(ordered) // 2
            self.leaves[node] = []
            first = self._build(ordered[:half])
            self.children[node] = (first, self._build(ordered[half:]))
        return node

    def floor_distance(self, point: list[int], node: int) -> int:
        """Exact squared distance from ``point`` to the node's bounding box."""

        total = 0
        for value, low, high in zip(point, self.low[node], self.high[node], strict=True):
            gap = low - value if value < low else value - high if value > high else 0
            total += gap * gap
        return total

    def nearest(self, point: list[int], count: int, accept: Callable[[int], bool]) -> list[int]:
        """Up to ``count`` accepted members nearest to ``point`` (ties: lower member)."""

        if count <= 0:
            return []
        frontier = [(0, 0)]
        best: list[tuple[int, int]] = []  # (-squared distance, -member), worst on top
        while frontier:
            floor_value, node = heappop(frontier)
            if len(best) == count and floor_value > -best[0][0]:
                break
            children = self.children[node]
            if children is not None:
                for child in children:
                    heappush(frontier, (self.floor_distance(point, child), child))
                continue
            for member in self.leaves[node]:
                if not accept(member):
                    continue
                item = (-sum((p - q) ** 2 for p, q in zip(point, self._point(member), strict=True)), -member)
                if len(best) < count:
                    heappush(best, item)
                elif item > best[0]:
                    heapreplace(best, item)
        return sorted(-member for _, member in best)


class _BudgetExceeded(Exception):
    """The sparse solver did more work than its budget allows."""


class _SparseAssignment:
    """Pass two (ADR 0080 points 1 to 4) without building the dense matrix.

    The same problem as ``_dense_displacement_pairs``: choose exactly ``k``
    allowed pairs with the least total cost, where a pair costs
    ``squared displacement * weight + (1 if the ids differ)``. It is solved
    as the square assignment of ADR 0080 point 4 with the dummy rows merged
    into one row node ``R`` of supply ``m - k`` and the dummy columns into
    one column node ``D`` of capacity ``n - k``, by the Hungarian method
    (shortest augmenting paths with potentials) over a sparse set of
    candidate pairs:

    1. Candidates: each record's same-id pair, its ``_NEIGHBOURS`` nearest
       allowed partners, and the ``_PARTNER_NEIGHBOURS`` allowed records
       nearest its same-id partner. When every record is paired, the centers
       are first shifted by the mean displacement (ADR 0080 point 4).
    2. Pricing: after solving, every allowed pair outside the candidates is
       checked against the potentials with a k-d tree; a pair whose reduced
       cost is not positive is added and its row re-solved. When none is
       left, the potentials prove the assignment optimal over all pairs.
    3. Uniqueness: the optimum is the only one exactly when the residual
       graph has no cycle of zero reduced cost; every pair outside the
       candidates has positive reduced cost, so the candidates suffice.

    ``solve`` returns ``(pairs, unique)``, or ``None`` when the work (arcs
    relaxed and tree nodes visited) exceeds ``_WORK_LIMIT`` or pricing takes
    more than ``_PRICING_ROUNDS`` rounds; the caller then decides the group.
    The work count, not the clock, bounds the time, so the result does not
    depend on the machine.
    """

    _NEIGHBOURS = 20
    _PARTNER_NEIGHBOURS = 6
    _ADD_PER_ROUND = 2
    _WORK_LIMIT = 12_000_000
    _PRICING_ROUNDS = 60

    def __init__(self, lefts: list[dict[str, Any]], rights: list[dict[str, Any]], k: int) -> None:
        self.lefts, self.rights, self.k = lefts, rights, k
        n, m = len(lefts), len(rights)
        self.n, self.m = n, m
        self.weight = n + m - k + 1  # more than the id mismatches of any assignment
        raw = [_usable_center(feature) for feature in lefts + rights]
        scaled = iter(_exact_integers([center for center in raw if center is not None]))
        centers: list[list[int] | None] = [None if center is None else next(scaled) for center in raw]
        self.left_centers, self.right_centers = centers[:n], centers[n:]
        if n == m == k and all(c is not None and len(c) == len(centers[0] or ()) for c in centers):
            # As in the dense solver: shifting the right centers by the mean
            # displacement changes every complete assignment's cost by the
            # same amount, so the optimum and its uniqueness are unchanged,
            # and a rigidly moved group becomes coincident. Scaled by n.
            lefts_full = [c for c in self.left_centers if c is not None]
            rights_full = [c for c in self.right_centers if c is not None]
            shift = [
                sum(right_axis) - sum(left_axis)
                for left_axis, right_axis in zip(zip(*lefts_full, strict=True), zip(*rights_full, strict=True), strict=True)
            ]
            self.left_centers = [[n * p + q for p, q in zip(c, shift, strict=True)] for c in lefts_full]
            self.right_centers = [[n * p for p in c] for c in rights_full]
        self.shape_keys = [
            json.dumps([[key, feature[key]] for key in _SHAPE_FACTS if key in feature]) for feature in lefts + rights
        ]
        self.shape_cache: dict[tuple[str, str], bool] = {}
        self.budget = self._WORK_LIMIT
        trees: dict[int, list[int]] = {}
        for j, center in enumerate(self.right_centers):
            if center is not None:
                trees.setdefault(len(center), []).append(j)
        self.trees = {length: _KdTree(self.right_centers, members) for length, members in trees.items()}
        self.edges: list[dict[int, int]] = []
        self.u: list[int] = []
        self.v: list[int] = []
        self.column_of_row: list[int] = []
        self.row_of_column: list[int] = []
        self.in_d: dict[int, None] = {}  # rows assigned to D, in insertion order
        self.of_r: dict[int, None] = {}  # columns assigned to R
        self.raised: dict[int, None] = dict.fromkeys(range(n))  # rows to price

    def _spend(self, amount: int) -> None:
        self.budget -= amount
        if self.budget < 0:
            raise _BudgetExceeded

    def _same_shape(self, i: int, j: int) -> bool:
        key = (self.shape_keys[i], self.shape_keys[self.n + j])
        if key not in self.shape_cache:
            self.shape_cache[key] = _pair_distance(self.lefts[i], self.rights[j], _SHAPE_FACTS) is not None
        return self.shape_cache[key]

    def _cost(self, i: int, j: int) -> int:
        a, b = self.left_centers[i], self.right_centers[j]
        squared = 0  # a same-id pair without usable centers (ADR 0080 point 3)
        if a is not None and b is not None and len(a) == len(b):
            squared = sum((p - q) ** 2 for p, q in zip(a, b, strict=True))
        return squared * self.weight + (0 if self.lefts[i]["id"] == self.rights[j]["id"] else 1)

    def _candidates(self) -> list[dict[int, int]]:
        right_of_id = {feature["id"]: j for j, feature in enumerate(self.rights)}
        edges: list[dict[int, int]] = []
        for i, feature in enumerate(self.lefts):
            row: dict[int, int] = {}
            origins: list[tuple[list[int], int]] = []
            center = self.left_centers[i]
            if center is not None:
                origins.append((center, self._NEIGHBOURS))
            if feature["id"] in right_of_id:
                j = right_of_id[feature["id"]]
                row[j] = self._cost(i, j)
                partner = self.right_centers[j]
                if partner is not None and center is not None and len(partner) == len(center):
                    # Where the record went if detection order held: a
                    # scaled part moves each record far from its own center.
                    origins.append((partner, self._PARTNER_NEIGHBOURS))
            tree = self.trees.get(len(center)) if center is not None else None
            if tree is not None:
                for origin, count in origins:
                    for j in tree.nearest(origin, count, partial(self._same_shape, i)):
                        row.setdefault(j, self._cost(i, j))
            self._spend(len(row))
            edges.append(row)
        return edges

    def solve(self) -> tuple[list[tuple[str, str]], bool] | None:
        try:
            return self._solve()
        except _BudgetExceeded:
            return None

    def _solve(self) -> tuple[list[tuple[str, str]], bool] | None:
        n, m, k = self.n, self.m, self.k
        self.edges = self._candidates()
        # Rows 0..n-1 are left records and row n is R; columns 0..m-1 are
        # right records and column m is D. The reduced cost of an arc is
        # cost - u[row] - v[column]. Every free arc keeps it >= 0 and every
        # held arc <= 0 (0 for a left record's arc, which is tight), which
        # is the optimality condition of the flow.
        self.u = [0] * (n + 1)
        self.v = [0] * (m + 1)
        if m == k:
            # Without R, each column may start at its cheapest candidate, as
            # in the dense solver; that shortens the augmenting paths.
            lowest: dict[int, int] = {}
            for arcs in self.edges:
                for j, cost in arcs.items():
                    if j not in lowest or cost < lowest[j]:
                        lowest[j] = cost
            for j, cost in lowest.items():
                self.v[j] = cost
        self.column_of_row = [-1] * n
        self.row_of_column = [-1] * m
        for row in range(n):
            self._insert(row)
        for _ in range(m - k):
            self._insert(n)
        for _ in range(self._PRICING_ROUNDS):
            if not self._price():
                pairs = [
                    (self.lefts[i]["id"], self.rights[j]["id"]) for i, j in enumerate(self.column_of_row) if j < m
                ]
                return pairs, not self._has_zero_cycle()
        return None

    def _insert(self, root: int) -> None:
        """Assign row ``root`` (a left record, or one unit of R) by one shortest augmenting path."""

        n, m, u, v = self.n, self.m, self.u, self.v
        capacity_d = n - self.k
        tentative: dict[int, int] = {}
        previous: dict[int, int] = {}
        done: dict[int, int] = {}
        row_distance: dict[int, int] = {}
        heap: list[tuple[int, int]] = []

        def relax(row: int, distance: int) -> None:
            if row == n:
                base = distance - u[n]
                self._spend(m)
                for j in range(m):
                    if j in self.of_r or j in done:
                        continue
                    value = base - v[j]
                    if j not in tentative or value < tentative[j]:
                        tentative[j], previous[j] = value, n
                        heappush(heap, (value, j))
                return
            base = distance - u[row]
            own = self.column_of_row[row]
            arcs = self.edges[row]
            self._spend(len(arcs) + 1)
            for j, cost in arcs.items():
                if j == own or j in done:
                    continue
                value = base + cost - v[j]
                if j not in tentative or value < tentative[j]:
                    tentative[j], previous[j] = value, row
                    heappush(heap, (value, j))
            if capacity_d and own != m and m not in done:
                value = base - v[m]
                if m not in tentative or value < tentative[m]:
                    tentative[m], previous[m] = value, row
                    heappush(heap, (value, m))

        # Heap nodes are the columns 0..m-1, D (m), and R (m + 1). A row is
        # reached only through a column it holds, by the reverse of that arc,
        # whose reduced cost is minus the forward one. R holds several
        # columns and its arcs to them need not be tight, so it is a heap
        # node; a left record holds one column and D's arcs stay tight.
        r_node = m + 1
        row_distance[root] = 0
        relax(root, 0)
        end = -1
        while heap:
            distance, node = heappop(heap)
            if node in done or tentative[node] != distance:
                continue
            done[node] = distance
            if node == r_node:
                row_distance[n] = distance
                relax(n, distance)
                continue
            if node == m:
                if len(self.in_d) < capacity_d:
                    end = node
                    break
                for row in list(self.in_d):
                    if row not in row_distance:
                        row_distance[row] = distance + u[row] + v[m]
                        relax(row, row_distance[row])
                continue
            owner = self.row_of_column[node]
            if owner == -1:
                end = node
                break
            if owner == n:
                value = distance + u[n] + v[node]
                if n not in row_distance and (r_node not in tentative or value < tentative[r_node]):
                    tentative[r_node], previous[r_node] = value, node
                    heappush(heap, (value, r_node))
            elif owner not in row_distance:
                row_distance[owner] = distance - (self.edges[owner][node] - u[owner] - v[node])
                relax(owner, row_distance[owner])
        # The id pairing is always a feasible assignment among the
        # candidates, so a free column is always reachable.
        assert end != -1
        # Every node at distance d < reach moves its potential by reach - d;
        # the rest, by 0. Reduced costs then stay >= 0 and the path is tight.
        reach = done[end]
        for row, distance in row_distance.items():
            if distance < reach:
                u[row] += reach - distance
                if row < n:
                    self.raised[row] = None
        for node, distance in done.items():
            if node != r_node:
                v[node] -= reach - distance
        column = end
        while True:
            row = previous[column]
            if row == n:
                left_column = previous[r_node] if row != root else -1
                self.of_r[column] = None
                self.row_of_column[column] = n
                if left_column != -1:
                    del self.of_r[left_column]
            else:
                left_column = self.column_of_row[row]
                self.column_of_row[row] = column
                if column == m:
                    self.in_d[row] = None
                else:
                    self.row_of_column[column] = row
                if left_column == m:
                    del self.in_d[row]
            if row == root:
                return
            column = left_column

    def _price(self) -> bool:
        """Add every allowed pair outside the candidates whose reduced cost is <= 0.

        Re-solves each row that gained one. Returns whether any was added.
        """

        u, v, weight, points = self.u, self.v, self.weight, self.right_centers
        ceilings: dict[int, list[int]] = {}
        for length, tree in self.trees.items():
            # The largest column potential under each node; children are
            # built after their parent, so a reverse scan sees them first.
            ceiling: list[int] = [0] * len(tree.low)
            for node in range(len(tree.low) - 1, -1, -1):
                children = tree.children[node]
                if children is None:
                    ceiling[node] = max(v[j] for j in tree.leaves[node])
                else:
                    ceiling[node] = max(ceiling[children[0]], ceiling[children[1]])
            ceilings[length] = ceiling
            self._spend(len(tree.low))
        added: list[int] = []
        # Column potentials only fall after the start and a row potential
        # only rises in _insert, so a pair priced positive stays positive
        # until its row potential rises: only those rows are priced again.
        raised, self.raised = sorted(self.raised), {}
        for i in raised:
            center = self.left_centers[i]
            if center is None or len(center) not in self.trees:
                continue
            tree, ceiling = self.trees[len(center)], ceilings[len(center)]
            # A pair (i, j) outside the candidates costs squared * weight + 1;
            # it can matter only when that is at most u[i] + v[j].
            limit = u[i] - 1
            row = self.edges[i]
            found: list[tuple[int, int]] = []
            stack = [0]
            while stack:
                node = stack.pop()
                self._spend(1)
                if tree.floor_distance(center, node) * weight > limit + ceiling[node]:
                    continue
                children = tree.children[node]
                if children is not None:
                    stack.extend(children)
                    continue
                for j in tree.leaves[node]:
                    # Outside the candidates the ids differ (the same-id
                    # pair is always a candidate), so the cost is
                    # squared * weight + 1, as in _cost.
                    point = points[j]
                    assert point is not None
                    reduced = sum((p - q) ** 2 for p, q in zip(center, point, strict=True)) * weight - limit - v[j]
                    if reduced <= 0 and j not in row and self._same_shape(i, j):
                        found.append((reduced, j))
            if found:
                for _, j in sorted(found)[: self._ADD_PER_ROUND]:
                    row[j] = self._cost(i, j)
                added.append(i)
                if len(found) > self._ADD_PER_ROUND:
                    self.raised[i] = None  # the rest are priced again next round
        for i in added:
            row = self.edges[i]
            lowest = min(cost - v[j] for j, cost in row.items())
            if self.n > self.k:
                lowest = min(lowest, -v[self.m])
            if lowest < u[i]:
                u[i] = lowest
                own = self.column_of_row[i]
                if own == self.m:
                    del self.in_d[i]
                elif own != -1:
                    self.row_of_column[own] = -1
                self.column_of_row[i] = -1
        for i in added:
            if self.column_of_row[i] == -1:
                self._insert(i)
        return bool(added)

    def _has_zero_cycle(self) -> bool:
        """Whether the residual graph has a cycle of arcs with reduced cost 0.

        Nodes: rows 0..n (n is R), then columns n+1..n+1+m (the last is D).
        A row points to each column it could take at reduced cost 0; a
        column points back to the row(s) holding it.
        """

        n, m, u, v = self.n, self.m, self.u, self.v
        column_node = n + 1
        arcs: list[list[int]] = [[] for _ in range(n + m + 2)]
        for i, row in enumerate(self.edges):
            own = self.column_of_row[i]
            arcs[i] = [column_node + j for j, cost in row.items() if j != own and cost - u[i] - v[j] == 0]
            if n > self.k and own != m and -u[i] - v[m] == 0:
                arcs[i].append(column_node + m)
        if m > self.k:
            arcs[n] = [column_node + j for j in range(m) if j not in self.of_r and -u[n] - v[j] == 0]
        # The reverse of a held arc, where its reduced cost is 0 too.
        for j, owner in enumerate(self.row_of_column):
            held = -u[n] - v[j] if owner == n else self.edges[owner][j] - u[owner] - v[j]
            arcs[column_node + j] = [owner] if held == 0 else []
        arcs[column_node + m] = [row for row in self.in_d if -u[row] - v[m] == 0]
        # Iterative depth-first search: a grey node reached again closes a cycle.
        state = [0] * len(arcs)  # 0 white, 1 grey, 2 black
        for start in range(len(arcs)):
            if state[start]:
                continue
            state[start] = 1
            stack = [(start, iter(arcs[start]))]
            while stack:
                node, successors = stack[-1]
                for successor in successors:
                    if state[successor] == 1:
                        return True
                    if state[successor] == 0:
                        state[successor] = 1
                        stack.append((successor, iter(arcs[successor])))
                        break
                else:
                    state[node] = 2
                    stack.pop()
        return False


# The largest group pass two solves, counted as rows of the square
# assignment (left records plus right records minus shared ids). A larger
# group pairs by id, which is the ADR 0071 rule and the same result whenever
# detection order did not change. The worst measured group (a widened plate)
# takes about 4 s at 2,500 rows and 6 s at 3,000 (ADR 0080, addendum on
# pairing cost).
ASSIGNMENT_SIZE_LIMIT = 2500

# The dense solver below is cubic in pure Python (about 1.5 s at 400 rows,
# 25 s at 1,000). It decides the groups up to this size whose optimum is not
# unique, so that the remaining ties resolve exactly as before the sparse
# solver existed.
DENSE_SIZE_LIMIT = 500


def _group_displacement_pairs(lefts: list[dict[str, Any]], rights: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Pass two for one (kind, source_object) group, records sorted by id.

    Makes as many pairs as there are ids on both sides, using only same-id
    pairs and same-shape pairs with usable centers, with the least total
    squared center displacement and then the most same-id pairs (ADR 0080
    points 1 to 4). A group over ``ASSIGNMENT_SIZE_LIMIT`` pairs by id alone.

    The sparse solver finds the optimum and says whether it is the only one.
    When it is, every exact solver returns it. When it is not, a group up to
    ``DENSE_SIZE_LIMIT`` is solved again by the dense solver, whose scan
    order has always broken such ties; a larger group keeps the sparse
    solver's choice, or pairs by id if that solver gave up.
    """

    shared_ids = {feature["id"] for feature in lefts} & {feature["id"] for feature in rights}
    k = len(shared_ids)
    if not k:
        return []
    n, m = len(lefts), len(rights)
    id_pairs = [(feature_id, feature_id) for feature_id in sorted(shared_ids)]
    if n + m - k > ASSIGNMENT_SIZE_LIMIT:
        return id_pairs
    sparse = _SparseAssignment(lefts, rights, k).solve()
    if sparse is not None and sparse[1]:
        return sparse[0]
    if n + m - k <= DENSE_SIZE_LIMIT:
        return _dense_displacement_pairs(lefts, rights, k)
    return sparse[0] if sparse is not None else id_pairs


def _dense_displacement_pairs(lefts: list[dict[str, Any]], rights: list[dict[str, Any]], k: int) -> list[tuple[str, str]]:
    """Pass two by the dense assignment of ADR 0080 point 4: O(N^2) memory, O(N^3) time."""

    n, m = len(lefts), len(rights)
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
