"""Checks on published objects and their exports.

``dimension`` and ``topology`` (scalar targets), ``clearance`` (bounding box
or exact BREP from STEP), ``interference``, and ``bend``. Each function
returns one check record; a bad reference fails that check alone (ADR 0021).
"""

from __future__ import annotations

from math import isfinite, sqrt
from numbers import Real
from pathlib import Path
from typing import Any, cast

from cadx.check_refs import checked_object_index, numeric_expectation, numeric_status, resolve_dimension, spatial_list
from cadx.files import read_json
from cadx.shared import require_vector3, resolve_export_path


def _resolve_dimension_or_error(spatial: dict[str, Any], check: dict[str, Any]) -> tuple[Any, dict[str, Any] | None]:
    """Resolve a target value, or return a graceful failed-check record.

    A mistyped target (e.g. ``obj.plate.solids`` missing the ``.topology``
    segment) is a common authoring error; it fails the one check with a
    descriptive error rather than raising and aborting the whole evaluation,
    matching how the assembly checks degrade on bad selectors.
    """

    try:
        return resolve_dimension(spatial, check["target"]), None
    except (KeyError, ValueError, IndexError, TypeError) as exc:
        return None, {
            "id": check["id"],
            "type": check["type"],
            "status": "fail",
            "error": f"could not resolve target {check['target']!r}: {exc}",
        }


def _scalar_or_error(observed: Any, check: dict[str, Any]) -> tuple[float | None, dict[str, Any] | None]:
    """Coerce a resolved target value to a scalar, or build a failed record.

    Resolution can succeed and still hand back something no numeric clause can
    judge: a vector (the author forgot a trailing ``.x``) or ``None`` (a
    topology selector the object could not count). Those fail the one check
    with a descriptive error, completing the graceful-degradation contract that
    ``_resolve_dimension_or_error`` starts.
    """

    try:
        return float(observed), None
    except (TypeError, ValueError):
        return None, {
            "id": check["id"],
            "type": check["type"],
            "status": "fail",
            "observed": observed,
            "error": f"target {check['target']!r} resolved to non-numeric value {observed!r}",
        }


def _part_frame_target(check: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve the effective target path for a check's optional ``frame`` (ADR 0049).

    ``frame`` defaults to ``"world"`` — byte-identical to pre-ADR behavior, the
    target is used unchanged. ``frame: "part"`` (D-025) measures the same
    dimension in the part's own frame by rewriting the target's ``bbox`` path
    segment to ``bbox_local`` (the part-frame bounding box recorded at publish
    time), so ``obj.x.bbox.size.y`` becomes ``obj.x.bbox_local.size.y``. Any
    other value fails the one check loudly with a descriptive error rather than
    silently measuring in the wrong frame — the exact failure D-025 removes.
    An unknown ``frame`` value is rejected earlier, by validation (ADR 0060).

    Returns ``(effective_target, None)`` on success or ``(None, error_record)``.
    """

    target = check["target"]
    # Validation (ADR 0060) restricts ``frame`` to "world" or "part".
    if check.get("frame", "world") == "world":
        return target, None
    # Redirect the bbox segment to bbox_local; only the first match is
    # rewritten so a label literally named "bbox" cannot be corrupted.
    segments = target.split(".")
    for index, segment in enumerate(segments):
        if segment == "bbox":
            segments[index] = "bbox_local"
            return ".".join(segments), None
    return None, {
        "id": check["id"],
        "type": check["type"],
        "status": "fail",
        "error": f"frame 'part' requires a bbox target; {target!r} has no 'bbox' segment",
    }


def check_scalar_target(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a scalar exact/range check (``dimension`` and ``topology``)."""

    effective_target, frame_error = _part_frame_target(check)
    if frame_error is not None:
        return frame_error
    # Resolve against the (possibly frame-rewritten) target without mutating the
    # caller's check dict.
    check = {**check, "target": effective_target}
    observed, error = _resolve_dimension_or_error(spatial, check)
    if error is not None:
        return error
    scalar, error = _scalar_or_error(observed, check)
    if error is not None:
        return error
    assert scalar is not None  # _scalar_or_error returns exactly one of (value, error)
    expected = numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = numeric_status(scalar, check)
    return {
        "id": check["id"],
        "type": check["type"],
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "tolerance": tolerance,
    }


def _bbox_corners(obj: dict[str, Any]) -> tuple[list[float], list[float]]:
    """Return an object's ``bbox`` ``(min, max)`` from ``spatial.json``.

    Raises ``ValueError`` naming the object and corner when a corner is not
    three finite numbers (ADR 0072), and ``KeyError`` when ``bbox`` or a
    corner is missing.
    """

    bbox = obj["bbox"]
    label = obj.get("label")
    return (
        require_vector3(bbox["min"], f"object {label!r} bbox.min"),
        require_vector3(bbox["max"], f"object {label!r} bbox.max"),
    )


def _aabb_clearance(left: dict[str, Any], right: dict[str, Any]) -> float:
    """Compute axis-aligned bounding-box clearance between two objects.

    The result is exact for separated boxes and zero for overlapping boxes.
    It is an approximation of real shape clearance, but it is deterministic
    from `spatial.json` and cheap enough for the default evaluator path.
    """

    left_min, left_max = _bbox_corners(left)
    right_min, right_max = _bbox_corners(right)
    gaps = [
        max(right_min[axis] - left_max[axis], left_min[axis] - right_max[axis], 0)
        for axis in range(3)
    ]
    return sqrt(sum(gap * gap for gap in gaps))


def check_clearance(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Evaluate minimum AABB clearance between two spatial objects.

    A malformed reference or an unpublished label fails this one check with an
    ``error`` naming every bad reference, matching the exact method and the ADR
    0021 contract; it never aborts the evaluation.
    """

    left_ref, right_ref = check["between"]
    objects = checked_object_index(spatial)
    problems = []
    for ref in (left_ref, right_ref):
        try:
            label = _label_from_ref(ref)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        if label not in objects:
            problems.append(f"no object {label!r}")
    if problems:
        return {
            "id": check["id"],
            "type": "clearance",
            "method": "aabb",
            "status": "fail",
            "error": "; ".join(problems),
            "between": check["between"],
            "tolerance": check.get("tolerance", 0),
        }
    observed = _aabb_clearance(objects[_label_from_ref(left_ref)], objects[_label_from_ref(right_ref)])
    expected = numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = numeric_status(observed, check)
    return {
        "id": check["id"],
        "type": "clearance",
        "method": "aabb",
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "tolerance": tolerance,
        "between": check["between"],
    }


def _label_from_ref(ref: str) -> str:
    """Return the object label from a requirement object reference."""

    if not ref.startswith("obj."):
        raise ValueError(f"unsupported object reference {ref!r}")
    return ref.split(".", 1)[1]


def _step_export_index(run_dir: Path) -> dict[str, Path]:
    """Map published object labels to STEP export paths."""

    diagnostics = read_json(run_dir / "diagnostics.json")
    return {
        export["label"]: resolve_export_path(run_dir, export["path"])
        for export in diagnostics.get("exports", [])
        if export.get("format") == "step"
    }


def _exact_clearance_failure(check: dict[str, Any], error: str) -> dict[str, Any]:
    """Failed exact-clearance record for unresolvable inputs.

    Matches ``interference``'s graceful degradation: a label with no STEP export
    (synthetic publication, failed export, or typo) fails this one check with a
    descriptive error instead of raising a bare ``KeyError`` out of the whole
    evaluation.
    """

    return {
        "id": check["id"],
        "type": "clearance",
        "method": "exact",
        "status": "fail",
        "error": error,
        "between": check["between"],
        "tolerance": check.get("tolerance", 0),
    }


def check_exact_clearance(run_dir: Path, check: dict[str, Any]) -> dict[str, Any]:
    """Evaluate exact BREP clearance from exported STEP artifacts."""

    left_ref, right_ref = check["between"]
    try:
        left_label = _label_from_ref(left_ref)
        right_label = _label_from_ref(right_ref)
    except ValueError as exc:
        return _exact_clearance_failure(check, str(exc))
    try:
        exports = _step_export_index(run_dir)
    except Exception as exc:
        return _exact_clearance_failure(check, f"no readable diagnostics for STEP exports: {exc}")
    missing = [label for label in (left_label, right_label) if label not in exports]
    if missing:
        return _exact_clearance_failure(
            check, f"no STEP export for {', '.join(repr(label) for label in missing)}"
        )

    from build123d import import_step

    try:
        left_shape = import_step(exports[left_label])
        right_shape = import_step(exports[right_label])
        observed = float(left_shape.distance(right_shape))
    except Exception as exc:
        return _exact_clearance_failure(check, f"could not measure exact clearance: {exc}")
    expected = numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = numeric_status(observed, check)
    return {
        "id": check["id"],
        "type": "clearance",
        "method": "exact",
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "tolerance": tolerance,
        "between": check["between"],
    }


def _aabb_overlaps(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Whether two objects' bounding boxes overlap with positive penetration."""

    left_min, left_max = _bbox_corners(left)
    right_min, right_max = _bbox_corners(right)
    for axis in range(3):
        if left_max[axis] <= right_min[axis]:
            return False
        if right_max[axis] <= left_min[axis]:
            return False
    return True


def _interference_objects(
    spatial: dict[str, Any], check: dict[str, Any]
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Select the objects an interference check ranges over.

    Returns ``(objects, None)`` for a valid selection, or ``(None, error)`` when
    a ``between`` reference names an object that does not exist, so the check can
    report a descriptive failure instead of raising (matching
    ``feature_alignment``).
    """

    objects = spatial_list(spatial, "objects")
    if "between" not in check:
        return objects, None
    index = checked_object_index(spatial)
    selected: list[dict[str, Any]] = []
    for ref in check["between"]:
        try:
            label = _label_from_ref(ref)
        except (ValueError, AttributeError) as exc:
            return None, str(exc)
        if label not in index:
            return None, f"no object {ref!r}"
        selected.append(index[label])
    return selected, None


def check_interference(spatial: dict[str, Any], check: dict[str, Any], run_dir: Path) -> dict[str, Any]:
    """Flag every pair of solids that overlaps in the assembly frame.

    Exact BREP intersection volume is used when per-object STEP exports exist
    (``distance()`` cannot distinguish a true overlap from a face-to-face touch —
    both are 0). A synthetic publication with no STEP falls back to AABB overlap
    so evaluator logic stays testable without a CAD kernel.

    A STEP that cannot be loaded, or a pair whose intersection the kernel
    cannot compute, fails the check with an ``error`` naming it. An unmeasured
    pair is never counted as "no overlap": that is how a kernel API change once
    made every overlap pass (ADR 0030).
    """

    tolerance = float(check.get("tolerance", 1e-6))
    selected, error = _interference_objects(spatial, check)
    if error is not None:
        return {
            "id": check["id"],
            "type": "interference",
            "status": "fail",
            "error": error,
            "pairs": [],
            "overlaps": [],
            "tolerance": tolerance,
        }
    # _interference_objects returns exactly one of (objects, error).
    selected = cast(list[dict[str, Any]], selected)
    fallback_reason = None
    try:
        step_index = _step_export_index(run_dir)
    except Exception as exc:
        step_index = {}
        fallback_reason = f"no readable diagnostics.json to find STEP exports: {exc}"

    # ADR 0059: the method is chosen per check, never per pair, and recorded.
    without_step = [obj["label"] for obj in selected if obj["label"] not in step_index]
    if len(selected) < 2:
        fallback_reason = "fewer than two objects selected; no pair to measure"
    elif without_step and fallback_reason is None:
        fallback_reason = "every pair uses bounding-box overlap because some objects have no STEP export"
    use_exact = fallback_reason is None
    pairs: list[list[str]] = []
    overlaps: list[dict[str, Any]] = []
    errors: list[str] = []

    if use_exact:
        from build123d import import_step

        shapes: dict[str, Any] = {}
        for obj in selected:
            label = obj["label"]
            try:
                shape = import_step(step_index[label])
                # Depending on the OCCT version a garbage file either raises or
                # imports as an empty shape; treat both as unreadable.
                if not list(shape.faces()):
                    raise ValueError("STEP import produced no geometry")
                shapes[label] = shape
            except Exception as exc:
                errors.append(f"could not load STEP for {label!r}: {exc}")
        for left_index in range(len(selected)):
            for right_index in range(left_index + 1, len(selected)):
                left_label = selected[left_index]["label"]
                right_label = selected[right_index]["label"]
                if left_label not in shapes or right_label not in shapes:
                    continue  # already reported as an unreadable STEP
                try:
                    intersection = shapes[left_label].intersect(shapes[right_label])
                    volume = float(intersection.volume) if intersection is not None else 0.0
                except Exception as exc:
                    errors.append(
                        f"could not measure interference between {left_label!r} and {right_label!r}: {exc}"
                    )
                    continue
                if volume > tolerance:
                    pairs.append([left_label, right_label])
                    overlaps.append({"labels": [left_label, right_label], "volume": volume})
    else:
        for left_index in range(len(selected)):
            for right_index in range(left_index + 1, len(selected)):
                left = selected[left_index]
                right = selected[right_index]
                if _aabb_overlaps(left, right):
                    pairs.append([left["label"], right["label"]])
                    overlaps.append({"labels": [left["label"], right["label"]], "volume": None})

    result: dict[str, Any] = {
        "id": check["id"],
        "type": "interference",
        "status": "pass" if not pairs and not errors else "fail",
        "method": "exact" if use_exact else "aabb",
        "pairs": pairs,
        "overlaps": overlaps,
        "tolerance": tolerance,
    }
    if not use_exact:
        result["fallback_reason"] = fallback_reason
        result["objects_without_step"] = without_step
    if errors:
        result["error"] = "; ".join(errors)
    return result


def _finite(value: Any, name: str) -> float:
    """Return ``value`` as a float, or raise ``ValueError`` naming ``name``.

    Rejects booleans (``float(True)`` is 1), strings, and non-finite numbers,
    which would match a bend by coincidence or put NaN into ``checks.json``.
    """

    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a finite number: {value!r} is not a number")
    if not isfinite(value):
        raise ValueError(f"{name} must be a finite number: {value!r} is not finite")
    return float(value)


def _bend_clause_matches(bends: list[tuple[int, dict[str, Any]]], key: str, wanted: float, tolerance: float) -> bool:
    """Whether some bend row states ``key`` within ``tolerance`` of ``wanted``.

    ``bends`` pairs each row with its index in ``bends.json``. A row without
    the value (missing or null) never matches: reading it as 0 made ``angle:
    0`` match every such row. A row that states 0 does match, since a sharp
    bend has ``inside_radius`` 0 (ADR 0075). Raises ``ValueError`` naming the
    row for a value that is not a finite number.
    """

    matched = False
    for index, bend in bends:
        value = bend.get(key)
        if value is None:
            continue
        if abs(_finite(value, f"bends.json row {index} {key}") - wanted) <= tolerance:
            matched = True
    return matched


def check_bend(run_dir: Path, check: dict[str, Any], spatial: dict[str, Any] | None = None) -> dict[str, Any]:
    """Assert sheet-metal bends from ``bends.json`` (ADR 0016).

    Optional clauses: ``count`` (exact bend count), and ``angle`` /
    ``inside_radius`` / ``direction`` which require at least one bend matching the
    value (numeric clauses within ``tolerance``). A run with no bend table fails
    with a descriptive error rather than raising.

    ``object: obj.<label>`` restricts every clause to that part's bend rows
    (ADR 0059). The label must be an object in ``spatial``; a typo would
    otherwise read as a part with no bends.
    """

    label = None
    if "object" in check:
        ref = check["object"]
        try:
            label = _label_from_ref(ref)
        except (ValueError, AttributeError):
            label = None
        if label is None or label not in checked_object_index(spatial or {}):
            return {
                "id": check["id"],
                "type": "bend",
                "status": "fail",
                "object": ref,
                "error": f"no object {ref!r}; expected obj.<label> of a published part",
            }

    try:
        table = read_json(run_dir / "bends.json")
    except Exception as exc:
        return {
            "id": check["id"],
            "type": "bend",
            "status": "fail",
            "error": f"no bend table: {exc}",
            "observed": {"count": 0, "bends": []},
        }

    # A non-finite clause would be echoed into ``expected`` as Infinity/NaN.
    numeric = {key: _finite(check[key], f"bend {key}") for key in ("count", "angle", "inside_radius") if key in check}
    tolerance = _finite(check.get("tolerance", 0), "bend tolerance")
    indexed = list(enumerate(table.get("bends", [])))
    if label is not None:
        indexed = [(index, bend) for index, bend in indexed if bend.get("label") == label]
    bends = [bend for _, bend in indexed]
    passed = True
    if "count" in check:
        passed = passed and len(bends) == numeric["count"]
    for key in ("angle", "inside_radius"):
        # Every row is judged, so a malformed row fails even after a match.
        if key in check and not _bend_clause_matches(indexed, key, numeric[key], tolerance):
            passed = False
    if "direction" in check:
        passed = passed and any(bend.get("direction") == check["direction"] for bend in bends)

    expected = {key: check[key] for key in ("count", "angle", "inside_radius", "direction") if key in check}
    result = {
        "id": check["id"],
        "type": "bend",
        "status": "pass" if passed else "fail",
        "observed": {"count": len(bends), "bends": bends},
        "expected": expected,
    }
    if label is not None:
        result["object"] = check["object"]
    return result
