"""Run-to-run comparison helpers.

Comparison gives agents a low-noise way to understand whether a code edit
changed the intended geometry. It reads each run's ``spatial.json`` (and
``checks.json`` when both runs have one) and reports what appeared,
disappeared, moved, or changed status. The output shape is ADR 0065 and the
README "Comparing runs" section.
"""

from __future__ import annotations

from math import isclose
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


def _same(left: Any, right: Any) -> bool:
    """Structural equality with numbers compared within ``TOLERANCE``."""

    # bool is an int subclass; a flag that became a number is a change.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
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


def _compare_object(left: dict[str, Any], right: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return ``(deltas, changed)`` for one object present in both runs."""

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
    """Largest ``|a - b|`` over its ``math.isclose`` bound; at most 1 means equal."""

    worst = 0.0
    for a, b in zip(left, right, strict=True):
        bound = max(TOLERANCE["relative"] * max(abs(a), abs(b)), TOLERANCE["absolute"])
        worst = max(worst, abs(a - b) / bound)
    return worst


def _pair_distance(left: dict[str, Any], right: dict[str, Any]) -> float | None:
    """Distance between two located features, or ``None`` when they cannot pair.

    The distance is in units of the compare tolerance, so a pair is a candidate
    exactly when every locating fact would compare as equal.
    """

    worst = 0.0
    for key in _LOCATING_FACTS:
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
        key: {"left": old.get(key), "right": new.get(key)}
        for key in sorted((old.keys() | new.keys()) - skip)
        if key not in old or key not in new or not _same_fact(key, old[key], new[key], detected_pair)
    }


def _geometric_pairs(
    left: dict[str, dict[str, Any]], right: dict[str, dict[str, Any]]
) -> list[tuple[str, str]]:
    """Pair detection-numbered features by kind, object, and locating facts.

    Nearest candidate first; each record pairs at most once; equal distances
    break by left id, then right id, so the result does not depend on input
    order.
    """

    candidates: list[tuple[float, str, str]] = []
    for left_id, old in left.items():
        for right_id, new in right.items():
            if (old.get("kind"), old.get("source_object")) != (new.get("kind"), new.get("source_object")):
                continue
            distance = _pair_distance(old, new)
            if distance is not None:
                candidates.append((distance, left_id, right_id))
    pairs: list[tuple[str, str]] = []
    used_left: set[str] = set()
    used_right: set[str] = set()
    for _, left_id, right_id in sorted(candidates):
        if left_id in used_left or right_id in used_right:
            continue
        used_left.add(left_id)
        used_right.add(right_id)
        pairs.append((left_id, right_id))
    return pairs


def _compare_features(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Features added, removed, changed (per field), and renumbered (ADR 0071).

    Authored ids pair by id. Detection-numbered ids pair by geometry first, so
    a feature renumbered by an added hole is not reported as removed and
    added (``renumbered`` maps its left id to its right id); records left over
    then pair by id, so a moved feature is ``changed``. ``changed`` is keyed by
    the left id.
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
    # Pass two: a detected record that moved or resized keeps its id when
    # the edit did not renumber its kind on its object, so the same id is
    # the pre-ADR 0071 pairing. It is applied only to records pass one left,
    # so it never reports more added or removed than id pairing did.
    left_left = left_detected.keys() - {left_id for left_id, _ in geometric}
    right_left = right_detected.keys() - {right_id for _, right_id in geometric}
    pairs += [
        (feature_id, feature_id, True)
        for feature_id in left_left & right_left
        if (left_detected[feature_id].get("kind"), left_detected[feature_id].get("source_object"))
        == (right_detected[feature_id].get("kind"), right_detected[feature_id].get("source_object"))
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
    """Map check id to status from ``checks.json``, or ``None`` when absent."""

    path = run_dir / "checks.json"
    if not path.is_file():
        return None
    return {
        check["id"]: check.get("status")
        for check in read_json(path).get("checks", [])
        if isinstance(check, dict) and "id" in check
    }


def _compare_checks(left_run_dir: Path, right_run_dir: Path) -> dict[str, Any] | None:
    left, right = _check_statuses(left_run_dir), _check_statuses(right_run_dir)
    if left is None or right is None:
        return None
    return {
        "changed": {
            check_id: {"left": left[check_id], "right": right[check_id]}
            for check_id in sorted(left.keys() & right.keys())
            if left[check_id] != right[check_id]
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
    ``spatial.json``, or naming the object, metric, and run when a vector
    metric present on both sides is not three finite numbers (ADR 0072).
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
