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


def _vector_delta(left: list[float], right: list[float]) -> list[float]:
    """Subtract two equal-length numeric vectors without adding numpy."""

    return [right_value - left_value for left_value, right_value in zip(left, right, strict=False)]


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


def _metric(obj: dict[str, Any], name: str) -> Any:
    """Return one dotted metric of a spatial object, or ``None`` when absent."""

    if name == "bbox.center":
        bbox = obj.get("bbox") or {}
        if "min" not in bbox or "max" not in bbox:
            return None
        return [(low + high) / 2.0 for low, high in zip(bbox["min"], bbox["max"], strict=False)]
    section, key = name.split(".", 1)
    return (obj.get(section) or {}).get(key)


def _compare_object(left: dict[str, Any], right: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return ``(deltas, changed)`` for one object present in both runs."""

    deltas: dict[str, Any] = {}
    one_sided: list[str] = []
    changed = False
    for name in _VECTOR_METRICS + _SCALAR_METRICS:
        left_value, right_value = _metric(left, name), _metric(right, name)
        if left_value is None and right_value is None:
            continue
        if left_value is None or right_value is None:
            one_sided.append(name)
            continue
        if name in _VECTOR_METRICS:
            deltas[name] = _vector_delta(left_value, right_value)
        else:
            deltas[name] = right_value - left_value
        changed = changed or not _same(left_value, right_value)
    if one_sided:
        deltas["one_sided"] = sorted(one_sided)
    return deltas, changed or bool(one_sided)


def _compare_features(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Features added, removed, and changed (per field), keyed by feature id."""

    left_features, right_features = _feature_index(left), _feature_index(right)
    changed: dict[str, dict[str, Any]] = {}
    for feature_id in sorted(left_features.keys() & right_features.keys()):
        old, new = left_features[feature_id], right_features[feature_id]
        fields = {
            key: {"left": old.get(key), "right": new.get(key)}
            for key in sorted(old.keys() | new.keys())
            if key not in old or key not in new or not _same(old[key], new[key])
        }
        if fields:
            changed[feature_id] = fields
    return {
        "added": sorted(right_features.keys() - left_features.keys()),
        "removed": sorted(left_features.keys() - right_features.keys()),
        "changed": changed,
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


def _read_spatial(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "spatial.json"
    if not path.is_file():
        raise ValueError(
            f"{run_dir} has no spatial.json; compare needs two completed runs "
            "(run `cadx run`, or `cadx inspect` to rewrite spatial.json)"
        )
    return read_json(path)


def compare_runs(left_run_dir: Path, right_run_dir: Path) -> dict[str, Any]:
    """Compare two run directories that already contain ``spatial.json``.

    Returns a JSON-safe dict: ``status`` ``"ok"``, ``left`` and ``right`` (the
    paths as given), ``changes`` (objects added/removed, per-object deltas as
    ``right - left``, features added/removed/changed, and check status changes
    or ``None`` when either run has no ``checks.json``), and ``summary``
    (``identical``, the ``tolerance``, ``checks_compared``, and ``counts``).

    Raises ``ValueError`` naming the run directory when it has no
    ``spatial.json``.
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
