"""Requirement evaluation for inspected CAD runs.

The evaluator intentionally works from ``spatial.json`` instead of CAD objects.
This gives the coding agent deterministic observations even when it cannot
load or visually inspect the underlying geometry.
"""

from __future__ import annotations

import copy
import difflib
import re
from pathlib import Path
from math import acos, atan2, degrees, sqrt
from typing import Any, cast

import yaml

from cadx.dfm import RULES, evaluate_manufacturability
from cadx.files import RequirementsFileError, load_requirements, read_json, write_json, write_yaml
from cadx.shared import object_index, point_segment_distance, require_vector3, resolve_export_path


AXIS_INDEX = {"x": 0, "y": 1, "z": 2}


def _within_tolerance(observed: float, expected: float, tolerance: float) -> bool:
    """Compare numeric values using an absolute tolerance in model units."""

    return abs(observed - expected) <= tolerance


def _numeric_expectation(check: dict[str, Any]) -> Any:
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


def _numeric_status(observed: float, check: dict[str, Any]) -> bool:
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
    :func:`_evaluate_check` with its own message.
    """


_LIST_NOUNS = {"objects": "object", "features": "feature"}


def _spatial_list(spatial: dict[str, Any], key: str) -> list[Any]:
    """Return ``spatial[key]`` (``"objects"`` or ``"features"``).

    A missing key is an empty list (nothing published). Any other non-list
    value raises :class:`SpatialFactsError` naming ``spatial.json``.
    """

    value = spatial.get(key, [])
    if not isinstance(value, list):
        shown = "null" if value is None else type(value).__name__
        raise SpatialFactsError(f"spatial.json has no {_LIST_NOUNS[key]} list: {key!r} is {shown}")
    return value


def _object_index(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """:func:`cadx.shared.object_index` after checking the object list."""

    _spatial_list(spatial, "objects")
    return object_index(spatial)


def _resolve_dimension(spatial: dict[str, Any], target: str) -> Any:
    """Resolve target paths such as ``obj.plate.bbox.size.x``.

    The path grammar is deliberately small so agents can predict it. Object
    labels are addressed through ``obj.<label>`` and vector components may end
    in ``x``, ``y``, or ``z``.
    """

    parts = target.split(".")
    if len(parts) < 3 or parts[0] != "obj":
        raise ValueError(f"unsupported dimension target {target!r}")

    objects = _object_index(spatial)
    current: Any = objects[parts[1]]
    for part in parts[2:]:
        if isinstance(current, list) and part in AXIS_INDEX:
            current = current[AXIS_INDEX[part]]
        else:
            current = current[part]
    return current


def _resolve_dimension_or_error(spatial: dict[str, Any], check: dict[str, Any]) -> tuple[Any, dict[str, Any] | None]:
    """Resolve a target value, or return a graceful failed-check record.

    A mistyped target (e.g. ``obj.plate.solids`` missing the ``.topology``
    segment) is a common authoring error; it fails the one check with a
    descriptive error rather than raising and aborting the whole evaluation,
    matching how the assembly checks degrade on bad selectors.
    """

    try:
        return _resolve_dimension(spatial, check["target"]), None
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


def _check_scalar_target(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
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
    expected = _numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = _numeric_status(scalar, check)
    return {
        "id": check["id"],
        "type": check["type"],
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "tolerance": tolerance,
    }


def _aabb_clearance(left: dict[str, Any], right: dict[str, Any]) -> float:
    """Compute axis-aligned bounding-box clearance between two objects.

    The result is exact for separated boxes and zero for overlapping boxes.
    It is an approximation of real shape clearance, but it is deterministic
    from `spatial.json` and cheap enough for the default evaluator path.
    """

    left_min = left["bbox"]["min"]
    left_max = left["bbox"]["max"]
    right_min = right["bbox"]["min"]
    right_max = right["bbox"]["max"]
    gaps = [
        max(right_min[axis] - left_max[axis], left_min[axis] - right_max[axis], 0)
        for axis in range(3)
    ]
    return sqrt(sum(gap * gap for gap in gaps))


def _check_clearance(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Evaluate minimum AABB clearance between two spatial objects.

    A malformed reference or an unpublished label fails this one check with an
    ``error`` naming every bad reference, matching the exact method and the ADR
    0021 contract; it never aborts the evaluation.
    """

    left_ref, right_ref = check["between"]
    objects = _object_index(spatial)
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
    expected = _numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = _numeric_status(observed, check)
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


def _check_exact_clearance(run_dir: Path, check: dict[str, Any]) -> dict[str, Any]:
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
    expected = _numeric_expectation(check)
    tolerance = check.get("tolerance", 0)
    passed = _numeric_status(observed, check)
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


def _feature_selector(check: dict[str, Any]) -> dict[str, Any]:
    """Return the effective feature selector of a feature check (ADR 0059).

    ``selector`` uses the :func:`_resolve_features` grammar; a top-level
    ``kind`` is shorthand for ``selector.kind`` (the original ``feature_count``
    form). Raises ``ValueError`` when both name a kind, because it is unclear
    which one the author meant.
    """

    selector = dict(check.get("selector") or {})
    if "kind" in check:
        if "kind" in selector:
            raise ValueError("give 'kind' either at the top level or in 'selector', not both")
        selector["kind"] = check["kind"]
    return selector


def _select_features(spatial: dict[str, Any], selector: dict[str, Any]) -> list[dict[str, Any]]:
    """Return every feature matching ``selector``; no match is an empty list."""

    features = _spatial_list(spatial, "features")
    if "id" in selector:
        return [feature for feature in features if feature.get("id") == selector["id"]]
    kind = selector.get("kind")
    source = selector.get("source_object")
    return [
        feature
        for feature in features
        if (kind is None or feature.get("kind") == kind)
        and (source is None or feature.get("source_object") == source)
    ]


def _check_feature_count(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Count the selected features against ``equals``/``min``/``max`` (ADR 0059)."""

    selected = _select_features(spatial, _feature_selector(check))
    return {
        "id": check["id"],
        "type": "feature_count",
        "status": "pass" if _numeric_status(len(selected), check) else "fail",
        "observed": len(selected),
        "expected": _numeric_expectation(check),
    }


def _check_feature_dimension(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Judge a property of every selected feature against ``equals``/``min``/``max``.

    An empty selection fails: there is nothing to judge.
    """

    selected = _select_features(spatial, _feature_selector(check))
    property_name = check["property"]
    observed: list[Any] = [feature.get(property_name) for feature in selected]
    tolerance = check.get("tolerance", 0)
    result = {
        "id": check["id"],
        "type": "feature_dimension",
        "observed": observed,
        "expected": _numeric_expectation(check),
        "tolerance": tolerance,
    }
    # A selected feature may simply not carry the property (or carry a
    # non-numeric value); that is an authoring/publication mismatch, so the one
    # check fails with the offending feature named rather than crashing the
    # whole evaluation on float(None).
    values: list[float] = []
    for feature, value in zip(selected, observed, strict=True):
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            result["status"] = "fail"
            result["error"] = (
                f"feature {feature.get('id')!r} has no numeric {property_name!r} (got {value!r})"
            )
            return result
    passed = bool(values) and all(_numeric_status(value, check) for value in values)
    result["status"] = "pass" if passed else "fail"
    return result


def _resolve_features(spatial: dict[str, Any], selector: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """Resolve a feature selector to all matching features, or an error message.

    A selector is either ``{"id": "feat.x"}`` (exact id) or a
    ``{"kind": ..., "source_object": "obj.label"}`` filter. The alignment check
    consumes the full match list so it can pair the best-aligned features rather
    than relying on detection order being identical across parts.
    """

    matches = _select_features(spatial, selector)
    if "id" in selector:
        return matches, None if matches else f"no feature with id {selector['id']!r}"
    return matches, None if matches else f"no feature matching {selector!r}"


def _vector3(value: Any) -> list[float] | None:
    """Return ``value`` as three floats, or ``None`` when it is not a 3-vector."""

    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        return [float(component) for component in value]
    except (TypeError, ValueError):
        return None


def _unit_vector(vector: list[float]) -> list[float]:
    """Return a unit vector, preserving the zero vector."""

    length = sqrt(sum(component * component for component in vector))
    if length == 0:
        return [0.0, 0.0, 0.0]
    return [component / length for component in vector]


def _axis_alignment(feature_a: dict[str, Any], feature_b: dict[str, Any]) -> tuple[float, float]:
    """Return ``(axis_offset, axis_angle_deg)`` for two cylindrical features.

    ``axis_offset`` is the perpendicular distance between the two axis lines
    measured at their published centers (the component of the center-to-center
    vector that is perpendicular to the first axis); ``axis_angle_deg`` is the
    angle between the axis directions, with anti-parallel treated as aligned.
    Two coaxial holes give ``(0, 0)`` regardless of where along the axis their
    centers were published.
    """

    # ADR 0072: a short, boolean, or non-finite vector raises (naming the
    # feature and field) instead of giving a wrong angle or offset.
    center_a = require_vector3(feature_a["center"], f"feature {feature_a.get('id')!r} center")
    center_b = require_vector3(feature_b["center"], f"feature {feature_b.get('id')!r} center")
    axis_a = _unit_vector(require_vector3(feature_a["axis"], f"feature {feature_a.get('id')!r} axis"))
    axis_b = _unit_vector(require_vector3(feature_b["axis"], f"feature {feature_b.get('id')!r} axis"))

    dot = min(1.0, max(-1.0, abs(sum(a * b for a, b in zip(axis_a, axis_b, strict=True)))))
    angle = degrees(acos(dot))

    between = [b - a for a, b in zip(center_a, center_b, strict=True)]
    along = sum(component * axis for component, axis in zip(between, axis_a, strict=True))
    perpendicular_squared = sum(component * component for component in between) - along * along
    offset = sqrt(max(perpendicular_squared, 0.0))
    return offset, angle


def _check_feature_alignment(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Assert two features are coaxial and diameter-compatible within tolerance."""

    selector_a, selector_b = check["features"]
    features_a, error_a = _resolve_features(spatial, selector_a)
    features_b, error_b = _resolve_features(spatial, selector_b)
    tolerance = float(check.get("tolerance", 0))
    diameter_tolerance = float(check.get("diameter_tolerance", tolerance))

    if not features_a or not features_b:
        return {
            "id": check["id"],
            "type": "feature_alignment",
            "status": "fail",
            "error": error_a or error_b,
            "features": [selector_a.get("id"), selector_b.get("id")],
            "tolerance": tolerance,
        }

    # Alignment needs a center and an axis on every candidate. An explicit
    # ``publish_feature`` may omit ``axis`` (the starter design does). The
    # inspector fills it in when detection confirms the feature (ADR 0066); an
    # unconfirmed publication still lacks it, so name the deficient feature
    # instead of failing on a bare ``KeyError: 'axis'``.
    for feature in [*features_a, *features_b]:
        absent = [key for key in ("center", "axis") if _vector3(feature.get(key)) is None]
        if absent:
            return {
                "id": check["id"],
                "type": "feature_alignment",
                "status": "fail",
                "error": f"feature {feature.get('id')!r} has no usable {' or '.join(repr(key) for key in absent)}; "
                "alignment needs a 3-vector center and axis on every selected feature",
                "features": [selector_a.get("id"), selector_b.get("id")],
                "tolerance": tolerance,
            }

    # When a selector matches several features (e.g. a whole bolt pattern), pair
    # the closest-to-coaxial features. This asks "does each hole on A have a
    # coaxial partner on B" without depending on the two parts' holes being
    # detected in the same order. A feature is never paired with itself, so a
    # too-broad selector that resolves both sides to the same feature cannot
    # produce a vacuous self-aligned pass.
    pairings = [
        (candidate_a, candidate_b, *_axis_alignment(candidate_a, candidate_b))
        for candidate_a in features_a
        for candidate_b in features_b
        if candidate_a is not candidate_b
    ]
    if not pairings:
        return {
            "id": check["id"],
            "type": "feature_alignment",
            "status": "fail",
            "error": "the two selectors resolve to the same feature; nothing to align",
            "features": [features_a[0].get("id"), features_a[0].get("id")],
            "tolerance": tolerance,
        }
    feature_a, feature_b, axis_offset, axis_angle_deg = min(
        pairings, key=lambda pairing: (pairing[2], pairing[3])
    )
    diameter_a = feature_a.get("diameter")
    diameter_b = feature_b.get("diameter")
    diameter_ok = True
    if diameter_a is not None and diameter_b is not None:
        diameter_ok = abs(float(diameter_a) - float(diameter_b)) <= diameter_tolerance

    passed = axis_offset <= tolerance and axis_angle_deg <= tolerance and diameter_ok
    return {
        "id": check["id"],
        "type": "feature_alignment",
        "status": "pass" if passed else "fail",
        "features": [feature_a["id"], feature_b["id"]],
        "axis_offset": axis_offset,
        "axis_angle_deg": axis_angle_deg,
        "diameters": [diameter_a, diameter_b],
        "tolerance": tolerance,
        "diameter_tolerance": diameter_tolerance,
    }


def _aabb_overlaps(left_bbox: dict[str, list[float]], right_bbox: dict[str, list[float]]) -> bool:
    """Whether two axis-aligned bounding boxes overlap with positive penetration."""

    for axis in range(3):
        if left_bbox["max"][axis] <= right_bbox["min"][axis]:
            return False
        if right_bbox["max"][axis] <= left_bbox["min"][axis]:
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

    objects = _spatial_list(spatial, "objects")
    if "between" not in check:
        return objects, None
    index = _object_index(spatial)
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


def _check_interference(spatial: dict[str, Any], check: dict[str, Any], run_dir: Path) -> dict[str, Any]:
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
                if _aabb_overlaps(left["bbox"], right["bbox"]):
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
        value = _resolve_dimension(spatial, target)
    except (KeyError, ValueError, IndexError, TypeError) as exc:
        # The same failure set _resolve_dimension_or_error guards: a path can
        # also index into a scalar (TypeError) or past a vector (IndexError).
        return None, f"could not resolve center of mass target {target!r}: {exc}"
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None, f"center of mass target {target!r} is not a 3-vector"
    return [float(component) for component in value], None


def _check_center_of_mass(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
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


def _check_stability(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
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


def _check_bend(run_dir: Path, check: dict[str, Any], spatial: dict[str, Any] | None = None) -> dict[str, Any]:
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
        if label is None or label not in _object_index(spatial or {}):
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

    bends = table.get("bends", [])
    if label is not None:
        bends = [bend for bend in bends if bend.get("label") == label]
    tolerance = float(check.get("tolerance", 0))
    passed = True
    if "count" in check:
        passed = passed and len(bends) == check["count"]
    if "angle" in check:
        passed = passed and any(abs(float(bend.get("angle", 0)) - float(check["angle"])) <= tolerance for bend in bends)
    if "inside_radius" in check:
        passed = passed and any(
            abs(float(bend.get("inside_radius", 0)) - float(check["inside_radius"])) <= tolerance for bend in bends
        )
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


def _run_param_set(
    run_dir: Path, params: dict[str, Any], sweep_root: Path, timeout: float
) -> tuple[Path, str, list[dict[str, Any]]]:
    """Re-run the design's source snapshot with the full parameter mapping ``params``.

    The swept design is the run's own ``source_snapshot.py``, so the geometry the
    sweep evaluates matches the geometry the original run produced. The snapshot
    sits alone in the artifact directory, so its imports resolve against the
    original design directory recorded as ``source`` in the run's diagnostics.
    Returns the parameter set's run directory, its run status, and the worker's
    error records (empty on success).
    """

    from cadx.runner import run_design

    import_dir = None
    try:
        import_dir = Path(read_json(run_dir / "diagnostics.json")["source"]).parent
    except Exception:  # pragma: no cover - runs made by cadx always record source
        pass
    params_path = sweep_root / "params.yaml"
    write_yaml(params_path, params)
    payload = run_design(run_dir / "source_snapshot.py", params_path, sweep_root, timeout, import_dir)
    return Path(payload["artifact_dir"]), payload["status"], payload.get("errors", [])


def _base_params(run_dir: Path) -> dict[str, Any] | None:
    """Return the parameters the run executed with, or ``None`` if unrecorded.

    ``params.resolved.yaml`` is written before the worker starts and is what
    the worker hands the design, so it is the run's parameter record (ADR
    0058). A directory without it, or with a file that is not a mapping, gives
    ``None``; the caller then runs each set with its own parameters only.
    """

    path = run_dir / "params.resolved.yaml"
    if not path.exists():
        return None
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if loaded is None:
        return {}
    return loaded if isinstance(loaded, dict) else None


def _overlay_params(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Return ``base`` with a parametric set's ``overlay`` applied (ADR 0070).

    Where both values are mappings they merge key by key, to any depth; any
    other overlay value (scalar, list, ``None``, or a different type) replaces
    the base value whole. A set therefore cannot remove a key. The result is a
    deep copy: ``base`` is the recorded ``base_params`` shared by every set.
    """

    merged = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _overlay_params(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _range_violations(set_run_dir: Path) -> list[dict[str, Any]]:
    """Return a swept run's declared joint-limit violations (ADR 0039, D-009).

    Reads the set's ``diagnostics.json`` for ``mate_out_of_range`` warnings — the
    machine-visible record ADR 0025 already emits when a pose sits outside its
    declared ``angle_range`` / ``travel_range``. Each violation keeps the mate
    ``label`` and the warning ``message`` (which already names the pose value and
    the declared range), so a failing set report points straight at the joint
    that overshot. A run with no diagnostics degrades to "no violations": the
    absence of the warning file is not itself a limit violation.
    """

    try:
        diagnostics = read_json(set_run_dir / "diagnostics.json")
    except Exception:
        return []
    return [
        {"label": warning.get("label"), "message": warning.get("message")}
        for warning in diagnostics.get("warnings", [])
        if warning.get("type") == "mate_out_of_range"
    ]


def _sweep_dir_name(check_id: Any) -> str:
    """Map a check id to one safe directory name under ``sweeps/``.

    The sweep directory is deleted and recreated on every evaluation, and a
    check id is free text from ``requirements.yaml``. Used as a path, an id of
    ``..`` deletes the run directory and an absolute id deletes that path.
    Every character outside ``[A-Za-z0-9._-]`` becomes ``_``, and a name made
    only of dots is prefixed, so the result is always a single component that
    stays inside ``sweeps/``. Ordinary ids are unchanged. Two ids that differ
    only in replaced characters share a directory; sweeps run one at a time
    and each is read before the next starts, so only the leftover artifacts
    of the earlier one are lost.
    """

    name = re.sub(r"[^A-Za-z0-9._-]", "_", str(check_id))
    if not name.strip("."):
        name = f"_{name}"
    return name


def _check_parametric(run_dir: Path, check: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Run the design across parameter sets and aggregate ordinary sub-checks.

    Useful for tolerance/stack-up studies: each parameter set re-runs the design
    into ``<run_dir>/sweeps/<check id>/NNNN`` and the listed sub-checks are
    evaluated against that set's ``spatial.json``. The aggregate passes only when
    every set passes. The sweep directory is cleared each evaluation so re-running
    is idempotent; its name is the check id made path-safe by
    :func:`_sweep_dir_name`. Each set overlays the run's parameters (ADR 0058, 0070);
    the record's ``base_params`` is that base, or ``None`` with a ``warning``
    when the run directory has no parameter record.
    """

    import shutil

    # Read the required keys before touching the filesystem, so a malformed
    # check fails without first deleting an earlier sweep's artifacts.
    param_sets = check["params"]
    sweep_root = run_dir / "sweeps" / _sweep_dir_name(check["id"])
    if sweep_root.exists():
        shutil.rmtree(sweep_root)
    sweep_root.mkdir(parents=True, exist_ok=True)

    # ADR 0039 (D-009): opt-in enforcement of declared joint limits. Off by
    # default so every existing sweep behaves byte-for-byte as before (an
    # out-of-range pose stays a warning and the geometry is still placed as
    # requested); when on, a swept pose outside its declared range fails its set.
    fail_on_range = bool(check.get("fail_on_range_violation", False))

    # ADR 0058: each set overlays the run's own parameters, so a parameter the
    # set does not name keeps the value the run was executed with.
    base_params = _base_params(run_dir)

    sets: list[dict[str, Any]] = []
    for params in param_sets:
        set_run_dir, status, errors = _run_param_set(
            run_dir, _overlay_params(base_params or {}, params), sweep_root, timeout
        )
        if status != "ok":
            # Carry the worker's error type and message (traceback dropped to
            # keep checks.json compact; it stays in the set's diagnostics.json).
            set_errors = [{"type": err.get("type"), "message": err.get("message")} for err in errors]
            sets.append(
                {"params": params, "status": "fail", "run_status": status, "errors": set_errors, "checks": []}
            )
            continue
        spatial = read_json(set_run_dir / "spatial.json")
        sub_checks = [
            _evaluate_check(spatial, sub, set_run_dir, timeout, position)
            for position, sub in enumerate(check.get("checks", []))
        ]
        range_violations = _range_violations(set_run_dir) if fail_on_range else []
        set_passed = all(result["status"] == "pass" for result in sub_checks) and not range_violations
        set_record: dict[str, Any] = {
            "params": params,
            "status": "pass" if set_passed else "fail",
            "checks": sub_checks,
        }
        if range_violations:
            set_record["range_violations"] = range_violations
        sets.append(set_record)

    passed = sum(1 for entry in sets if entry["status"] == "pass")
    result: dict[str, Any] = {
        "id": check["id"],
        "type": "parametric",
        "status": "pass" if sets and passed == len(sets) else "fail",
        "passed": passed,
        "total": len(sets),
        "base_params": base_params,
        "sets": sets,
    }
    if base_params is None:
        result["warning"] = (
            "run directory has no usable params.resolved.yaml; "
            "each set ran with its own parameters only"
        )
    return result


def _view_cone_error(check: dict[str, Any], error: str) -> dict[str, Any]:
    """Failed ``view_cone`` record for malformed/unresolvable configuration.

    Matches the loud-error contract of ADR 0049 (unknown ``frame:``) and the
    assembly checks: a mistyped axis/half-angle/target fails this one check with a
    descriptive message naming the bad value, never a silent pass and never an
    aborted run.
    """

    return {"id": check["id"], "type": "view_cone", "status": "fail", "error": error}


def _resolve_point(spatial: dict[str, Any], spec: Any) -> tuple[list[float] | None, str | None]:
    """Resolve a point specification to a world 3-vector, or an error message.

    A point is either an explicit ``[x, y, z]`` list or a reference string. The
    reference reuses the dimension resolver (``_resolve_dimension``) so any path
    that lands on a 3-vector works (e.g.
    ``obj.<label>.mass_properties.center_of_mass``). As a convenience,
    ``obj.<label>.center`` and ``obj.<label>.bbox.center`` resolve to the midpoint
    of the object's world bounding box — objects carry a ``bbox`` but no ``center``
    key, so the midpoint is computed rather than looked up.
    """

    if isinstance(spec, (list, tuple)):
        if len(spec) != 3:
            return None, f"point {spec!r} is not a 3-vector"
        try:
            return [float(component) for component in spec], None
        except (TypeError, ValueError):
            return None, f"point {spec!r} has non-numeric components"

    if isinstance(spec, str):
        # Convenience shorthand for a bbox centre: obj.<label>.center or
        # obj.<label>.bbox.center. Everything between the label and the trailing
        # "center" must be empty or exactly "bbox".
        parts = spec.split(".")
        if len(parts) >= 2 and parts[0] == "obj" and parts[-1] == "center" and parts[2:-1] in ([], ["bbox"]):
            obj = _object_index(spatial).get(parts[1])
            if obj is None:
                return None, f"no object {spec!r}"
            bbox = obj.get("bbox")
            if not bbox or "min" not in bbox or "max" not in bbox:
                return None, f"object {parts[1]!r} has no bbox for center"
            # ADR 0072: a short or non-numeric corner is a named error, not a
            # midpoint with a coordinate missing.
            try:
                low_corner = require_vector3(bbox["min"], f"object {parts[1]!r} bbox.min")
                high_corner = require_vector3(bbox["max"], f"object {parts[1]!r} bbox.max")
            except ValueError as exc:
                return None, str(exc)
            return [(low + high) / 2 for low, high in zip(low_corner, high_corner, strict=True)], None
        try:
            value = _resolve_dimension(spatial, spec)
        except (KeyError, ValueError, IndexError, TypeError) as exc:
            return None, f"could not resolve point {spec!r}: {exc}"
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            return None, f"point {spec!r} did not resolve to a 3-vector"
        try:
            return [float(component) for component in value], None
        except (TypeError, ValueError):
            return None, f"point {spec!r} resolved to a non-numeric value {value!r}"

    return None, f"unsupported point specification {spec!r}"


def _bbox_test_points(bbox: dict[str, list[float]]) -> list[list[float]]:
    """Return the 8 corners AND the centre of a bounding box (9 points).

    ADR 0052 tests a target's whole extent, not just its centre: a jaw whose
    centre is visible but whose tip pokes out of the FOV cone must fail. The
    corner index bits select the low/high face on each axis.
    """

    low = bbox["min"]
    high = bbox["max"]
    corners = [
        [
            high[0] if index & 1 else low[0],
            high[1] if index & 2 else low[1],
            high[2] if index & 4 else low[2],
        ]
        for index in range(8)
    ]
    center = [(low[axis] + high[axis]) / 2 for axis in range(3)]
    return corners + [center]


def _segment_intersects_aabb(
    start: list[float], end: list[float], low: list[float], high: list[float], eps: float = 1e-9
) -> bool:
    """Whether the open segment ``start``->``end`` crosses an axis-aligned box.

    Slab method: intersect the segment's parameter range ``[0, 1]`` with each
    axis slab of the box. A positive-length overlap strictly inside the open
    segment counts as a crossing; an endpoint merely touching the box face
    (overlap collapsing to ``t=0`` or ``t=1``) does not, so a point lying on an
    occluder's own surface is not treated as occluded by that occluder.
    """

    t_enter, t_exit = 0.0, 1.0
    for axis in range(3):
        direction = end[axis] - start[axis]
        if abs(direction) < eps:
            # Segment runs parallel to this slab; it can only cross the box if it
            # already lies within the slab's extent.
            if start[axis] < low[axis] - eps or start[axis] > high[axis] + eps:
                return False
            continue
        t_low = (low[axis] - start[axis]) / direction
        t_high = (high[axis] - start[axis]) / direction
        if t_low > t_high:
            t_low, t_high = t_high, t_low
        t_enter = max(t_enter, t_low)
        t_exit = min(t_exit, t_high)
        if t_enter > t_exit:
            return False
    # Require a real crossing that lies strictly between the endpoints.
    return t_exit - t_enter > eps and t_exit > eps and t_enter < 1.0 - eps


def _point_in_cone(
    point: list[float], apex: list[float], axis_unit: list[float], half_angle_deg: float
) -> tuple[bool, bool, float | None]:
    """Classify a point against a view cone.

    Returns ``(inside, behind, angle_deg)``. ``behind`` is true when the point is
    on the apex plane or behind it (``dot(point - apex, axis) <= 0``): a camera
    does not see behind itself, and the apex direction is undefined, so such a
    point is never inside. ``angle_deg`` is the angle between ``point - apex`` and
    the axis for a forward point, or ``None`` for a behind point.
    """

    vector = [point[axis] - apex[axis] for axis in range(3)]
    along = sum(component * unit for component, unit in zip(vector, axis_unit, strict=True))
    if along <= 0:
        return False, True, None
    length = sqrt(sum(component * component for component in vector))
    # length > 0 here because along > 0 implies a non-zero vector.
    cosine = min(1.0, max(-1.0, along / length))
    angle_deg = degrees(acos(cosine))
    return angle_deg <= half_angle_deg, False, angle_deg


def _view_cone_target_points(
    spatial: dict[str, Any], target: Any
) -> tuple[list[list[float]] | None, str | None]:
    """Resolve a target to its test points, or an error message.

    An object reference ``obj.<label>`` contributes its bounding-box corners and
    centre (9 points); an explicit ``[x, y, z]`` list contributes that single
    point.
    """

    if isinstance(target, str):
        if not target.startswith("obj."):
            return None, f"unsupported target {target!r}; expected obj.<label> or a point"
        obj = _object_index(spatial).get(target.split(".", 1)[1])
        if obj is None:
            return None, f"no object {target!r}"
        bbox = obj.get("bbox")
        if not bbox or "min" not in bbox or "max" not in bbox:
            return None, f"target {target!r} has no bbox"
        return _bbox_test_points(bbox), None
    point, error = _resolve_point(spatial, target)
    if error is not None:
        return None, error
    assert point is not None  # _resolve_point returns exactly one of (value, error)
    return [point], None


def _check_view_cone(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Assert that targets lie inside a view cone, sightlines optionally clear.

    ADR 0052 (D-027): a field-of-view containment check. The cone is an apex
    point, an axis direction (normalized here), and a half-angle. Each target's
    test points (a target object's bbox corners+centre, or an explicit point) must
    fall inside the cone; with ``occluders`` present, the apex->point sightline
    must also miss every occluder's bounding box (an AABB approximation — see the
    ADR). Any malformed input fails the one check loudly rather than passing.
    """

    # --- Validate the cone axis. --------------------------------------------
    # ``axis``, ``half_angle_deg``, and ``apex`` are required keys (ADR 0060).
    axis = check["axis"]
    if not isinstance(axis, (list, tuple)) or len(axis) != 3:
        return _view_cone_error(check, f"axis {axis!r} is not a 3-vector")
    try:
        axis = [float(component) for component in axis]
    except (TypeError, ValueError):
        return _view_cone_error(check, f"axis {axis!r} has non-numeric components")
    axis_unit = _unit_vector(axis)
    if axis_unit == [0.0, 0.0, 0.0]:
        return _view_cone_error(check, f"axis {axis!r} is zero-length; a direction is required")

    # --- Validate the half-angle. -------------------------------------------
    half_angle_deg = float(check["half_angle_deg"])  # validated as a number
    if not 0 < half_angle_deg <= 180:
        return _view_cone_error(
            check, f"half_angle_deg {check['half_angle_deg']!r} must be in (0, 180]"
        )

    # --- Resolve the apex point. --------------------------------------------
    apex, error = _resolve_point(spatial, check["apex"])
    if error is not None:
        return _view_cone_error(check, f"could not resolve apex: {error}")
    assert apex is not None  # _resolve_point returns exactly one of (value, error)

    # --- Resolve occluder bounding boxes (optional). ------------------------
    occluders: list[tuple[list[float], list[float]]] = []
    for occluder in check.get("occluders", []) or []:
        if not isinstance(occluder, str) or not occluder.startswith("obj."):
            return _view_cone_error(check, f"unsupported occluder {occluder!r}; expected obj.<label>")
        obj = _object_index(spatial).get(occluder.split(".", 1)[1])
        if obj is None:
            return _view_cone_error(check, f"no occluder object {occluder!r}")
        bbox = obj.get("bbox")
        if not bbox or "min" not in bbox or "max" not in bbox:
            return _view_cone_error(check, f"occluder {occluder!r} has no bbox")
        occluders.append((bbox["min"], bbox["max"]))

    # --- Require at least one target. ---------------------------------------
    targets = check.get("targets")
    if not targets:
        return _view_cone_error(check, "missing 'targets'; a view_cone needs at least one target")

    # --- Test every target. -------------------------------------------------
    target_results: list[dict[str, Any]] = []
    for target in targets:
        points, error = _view_cone_target_points(spatial, target)
        if error is not None:
            return _view_cone_error(check, error)
        assert points is not None  # _view_cone_target_points returns exactly one of (value, error)

        worst_angle: float | None = None
        worst_point: list[float] | None = None
        behind_point: list[float] | None = None
        any_occluded = False
        for point in points:
            inside, behind, angle_deg = _point_in_cone(point, apex, axis_unit, half_angle_deg)
            if behind:
                if behind_point is None:
                    behind_point = point
            elif angle_deg is not None and (worst_angle is None or angle_deg > worst_angle):
                worst_angle = angle_deg
                worst_point = point
            if occluders and any(
                _segment_intersects_aabb(apex, point, low, high) for low, high in occluders
            ):
                any_occluded = True

        # A target fails if any point is behind the apex, any point exceeds the
        # half-angle, or any sightline is occluded. Reasons are prioritized so the
        # most fundamental visibility failure is reported first.
        angle_exceeds = worst_angle is not None and worst_angle > half_angle_deg
        record: dict[str, Any] = {
            "target": list(target) if isinstance(target, (list, tuple)) else target,
            "angle_deg": worst_angle,
            "occluded": any_occluded,
        }
        if behind_point is not None:
            record["status"] = "fail"
            record["reason"] = "behind_apex"
            record["worst_point"] = behind_point
        elif angle_exceeds:
            record["status"] = "fail"
            record["reason"] = "angle_exceeds_half_angle"
            record["worst_point"] = worst_point
        elif any_occluded:
            record["status"] = "fail"
            record["reason"] = "occluded"
        else:
            record["status"] = "pass"
        target_results.append(record)

    passed = all(result["status"] == "pass" for result in target_results)
    return {
        "id": check["id"],
        "type": "view_cone",
        "status": "pass" if passed else "fail",
        "apex": apex,
        "axis": axis_unit,
        "half_angle_deg": half_angle_deg,
        "occlusion_method": "aabb",
        "targets": target_results,
    }


class UnsupportedCheckType(ValueError):
    """A requirement names a ``type`` the evaluator does not implement.

    Kept distinct from the per-check guard in :func:`_evaluate_check`: an
    unknown type aborts the evaluation with a ``ValueError`` naming it, which
    is the documented contract (README, ADR 0020).
    """


# --- Requirement validation (ADR 0060) ---------------------------------------
#
# A value kind is one of the strings in ``_KIND_NAMES`` or ``"any"``, a tuple
# of allowed literal values (an enumeration), or a nested ``_Schema`` for a
# mapping. A trailing ``?`` also accepts ``null``; it is used only where the
# evaluator already reads ``null`` as "absent".

_KIND_NAMES = {
    "number": "a number",
    "string": "a string",
    "bool": "true or false",
    "list": "a list",
    "pair": "a list of two items",
    "mapping": "a mapping",
}


class _Schema:
    """Key table for one check type or one nested mapping (ADR 0060).

    ``required`` and ``optional`` map each key to its value kind. ``one_of``
    names keys of which at least one must be present. ``items`` maps a
    list-valued key to the kind of each of its entries. ``nonempty`` names
    list-valued keys whose empty list would leave the check asserting nothing.
    """

    def __init__(
        self,
        required: dict[str, Any] | None = None,
        optional: dict[str, Any] | None = None,
        one_of: tuple[str, ...] = (),
        items: dict[str, Any] | None = None,
        nonempty: tuple[str, ...] = (),
    ) -> None:
        self.required = required or {}
        # Free-text annotations are accepted everywhere (ADR 0060 decision 6).
        self.optional = {**(optional or {}), "description": "any", "note": "any"}
        self.one_of = one_of
        self.items = items or {}
        self.nonempty = nonempty

    @property
    def allowed(self) -> list[str]:
        return sorted({*self.required, *self.optional})


_NUMERIC_CLAUSES = {"equals": "number", "min": "number", "max": "number", "tolerance": "number"}
_EXPECTATION = ("equals", "min", "max")
_SELECTOR = _Schema(optional={"id": "string", "kind": "string", "source_object": "string"})
_RULE_BASE = {"min": "number?", "factor": "number", "severity": ("fail", "warn")}
# Rule-specific keys: dfm reads ``rule["blank_length"]`` only in min_flange.
_RULE_EXTRA = {"min_flange": {"blank_length": "number?"}}
# Item kinds with their own validators in ``_item_problems``.
_SUB_CHECK = "sub-check"
_DFM_RULE = "dfm-rule"

_CHECK_SCHEMAS: dict[str, _Schema] = {
    "dimension": _Schema(
        required={"target": "string"},
        optional={**_NUMERIC_CLAUSES, "frame": ("world", "part")},
        one_of=_EXPECTATION,
    ),
    "topology": _Schema(
        required={"target": "string"},
        optional={**_NUMERIC_CLAUSES, "frame": ("world", "part")},
        one_of=_EXPECTATION,
    ),
    "clearance": _Schema(
        required={"between": "pair"},
        optional={**_NUMERIC_CLAUSES, "method": ("aabb", "exact")},
        one_of=_EXPECTATION,
    ),
    "feature_count": _Schema(
        optional={**_NUMERIC_CLAUSES, "kind": "string", "selector": _SELECTOR},
        one_of=_EXPECTATION,
    ),
    "feature_dimension": _Schema(
        required={"property": "string"},
        optional={**_NUMERIC_CLAUSES, "kind": "string", "selector": _SELECTOR},
        one_of=_EXPECTATION,
    ),
    "feature_alignment": _Schema(
        required={"features": "pair"},
        optional={"tolerance": "number", "diameter_tolerance": "number"},
        items={"features": _SELECTOR},
    ),
    "interference": _Schema(optional={"between": "list", "tolerance": "number"}),
    "center_of_mass": _Schema(
        optional={
            "target": "string",
            "expected": "list",
            "region": _Schema(required={"min": "list", "max": "list"}),
            "tolerance": "number",
        },
        one_of=("expected", "region"),
    ),
    "stability": _Schema(
        required={"support": "list"},
        optional={
            "target": "string",
            "min_margin": "number",
            "com_height": "number?",
            "min_tip_angle_deg": "number",
        },
    ),
    "view_cone": _Schema(
        required={"apex": "any", "axis": "list", "half_angle_deg": "number", "targets": "list"},
        optional={"occluders": "list?"},
        nonempty=("targets",),
    ),
    "bend": _Schema(
        optional={
            "count": "number",
            "angle": "number",
            "inside_radius": "number",
            "direction": ("up", "down"),
            "tolerance": "number",
            "object": "string",
        },
        # Without a clause the check compares nothing and would pass.
        one_of=("count", "angle", "inside_radius", "direction"),
    ),
    "manufacturability": _Schema(
        required={"rules": "list"},
        optional={
            "thickness": "number?",
            "material": "any",
            "object": "string",
            "kind": "string",
            "exclude_detected": "bool",
            # dfm treats any value but "flat" as the folded (bbox) frame;
            # "folded" names that default so it can be written explicitly.
            "frame": ("flat", "folded"),
            "blank_length": "number?",
            "blank_width": "number?",
        },
        items={"rules": _DFM_RULE},
        nonempty=("rules",),
    ),
    "parametric": _Schema(
        required={"params": "list"},
        optional={"checks": "list", "fail_on_range_violation": "bool"},
        items={"params": "mapping", "checks": _SUB_CHECK},
        nonempty=("params",),
    ),
}

# Top-level keys of a requirements file (ADR 0069). Only ``checks`` is read;
# ``intent`` and ``assumptions`` are documented in the design spec and are not
# interpreted. Every comparison is in millimeters with no conversion, so a file
# that states another unit would be judged in the wrong one.
_REQUIREMENTS_SCHEMA = _Schema(
    optional={"checks": "list?", "units": ("mm",), "intent": "any", "assumptions": "any"},
)


def _kind_problem(name: str, value: Any, kind: Any) -> str | None:
    """Return why ``value`` does not match ``kind``, or ``None`` if it does."""

    if isinstance(kind, str) and kind.endswith("?"):
        if value is None:
            return None
        kind = kind[:-1]
    if kind == "any":
        return None
    if isinstance(kind, tuple):
        if value in kind:
            return None
        return f"{name} must be one of {', '.join(repr(option) for option in kind)}; got {value!r}"
    if isinstance(kind, _Schema):
        kind = "mapping"
    ok = {
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "string": isinstance(value, str),
        "bool": isinstance(value, bool),
        "list": isinstance(value, list),
        "pair": isinstance(value, list) and len(value) == 2,
        "mapping": isinstance(value, dict),
    }[kind]
    return None if ok else f"{name} must be {_KIND_NAMES[kind]}; got {value!r}"


def _schema_problems(entry: dict[str, Any], schema: _Schema, label: str) -> list[str]:
    """Validate one mapping against ``schema``; return every problem found.

    ``label`` names the mapping in the allowed-keys message (``"dimension"``,
    ``"selector"``). Raises :class:`UnsupportedCheckType` only for a parametric
    sub-check of an unknown type.
    """

    problems: list[str] = []
    allowed = schema.allowed
    key_problem = False
    for key in entry:
        if key not in schema.required and key not in schema.optional:
            key_problem = True
            close = difflib.get_close_matches(str(key), allowed, n=1, cutoff=0.6)
            hint = f" (did you mean {close[0]!r}?)" if close else ""
            problems.append(f"unknown key {key!r}{hint}")
    for key in schema.required:
        if key not in entry:
            key_problem = True
            problems.append(f"missing required key {key!r}")
    if schema.one_of and not any(key in entry for key in schema.one_of):
        problems.append(
            f"check declares none of {', '.join(repr(key) for key in schema.one_of)}; there is nothing to compare"
        )
    for key, kind in {**schema.required, **schema.optional}.items():
        if key not in entry:
            continue
        problem = _kind_problem(f"key {key!r}", entry[key], kind)
        if problem is not None:
            problems.append(problem)
            continue
        if isinstance(kind, _Schema):
            problems.extend(f"{key}: {nested}" for nested in _schema_problems(entry[key], kind, key))
        if key in schema.nonempty and not entry[key]:
            problems.append(f"key {key!r} is an empty list; there is nothing to check")
        if key in schema.items:
            for index, item in enumerate(entry[key]):
                problems.extend(_item_problems(item, schema.items[key], f"{key}[{index}]"))
    if key_problem:
        problems.append(f"allowed keys for {label}: {', '.join(allowed)}")
    return problems


def _item_problems(item: Any, kind: Any, label: str) -> list[str]:
    """Validate one entry of a list-valued key; ``label`` is e.g. ``rules[0]``."""

    if kind == _SUB_CHECK:
        error = _validate_check(item, nested=True)
        if error is None:
            return []
        name = item.get("id") if isinstance(item, dict) else None
        return [f"{label} ({name!r}): {error}" if name is not None else f"{label}: {error}"]
    if kind == _DFM_RULE:
        if not isinstance(item, dict):
            return [f"{label} must be a mapping; got {item!r}"]
        name = item.get("rule")
        if not isinstance(name, str) or name not in RULES:
            # dfm reports a missing or unknown rule name while the known rules
            # in the same check still run; the keys of such an entry cannot be
            # judged without knowing the rule.
            return []
        rule_schema = _Schema(required={"rule": "string"}, optional={**_RULE_BASE, **_RULE_EXTRA.get(name, {})})
        return [f"{label}: {problem}" for problem in _schema_problems(item, rule_schema, f"rule {name!r}")]
    if isinstance(kind, _Schema):
        if not isinstance(item, dict):
            return [f"{label} must be a mapping; got {item!r}"]
        return [f"{label}: {problem}" for problem in _schema_problems(item, kind, "a feature selector")]
    problem = _kind_problem(label, item, kind)
    return [problem] if problem else []


def _validate_check(check: Any, nested: bool = False) -> str | None:
    """Validate one requirement entry against ``_CHECK_SCHEMAS`` (ADR 0060).

    Returns ``None`` when the entry is valid, or one error string naming every
    problem. A ``type`` missing from the table returns ``None`` so dispatch
    raises :class:`UnsupportedCheckType` as before; inside a parametric check
    (``nested``) such a sub-check raises here, before any set runs.
    """

    if not isinstance(check, dict):
        return f"check must be a mapping, got {type(check).__name__}: {check!r}"
    missing = [key for key in ("id", "type") if key not in check]
    if missing:
        return f"check is missing required key(s) {missing}"
    schema = _CHECK_SCHEMAS.get(check["type"])
    if schema is None:
        if nested:
            raise UnsupportedCheckType(f"unsupported check type {check['type']!r}")
        return None
    body = {key: value for key, value in check.items() if key not in ("id", "type")}
    problems = _schema_problems(body, schema, str(check["type"]))
    return "; ".join(problems) if problems else None


def load_checks(requirements_path: Path) -> list[Any]:
    """Load a requirements file and return its checks (ADR 0069).

    Raises :class:`RequirementsFileError` naming the path and every problem
    when the file cannot be loaded, has a top-level key outside
    ``_REQUIREMENTS_SCHEMA``, or defines no checks. The entries themselves
    are not judged here; each is validated in :func:`_evaluate_check`.
    """

    requirements = load_requirements(requirements_path)
    problems = _schema_problems(requirements, _REQUIREMENTS_SCHEMA, "a requirements file")
    checks = requirements.get("checks")
    if checks is None or checks == []:
        # A gate that checks nothing must never report a pass. Any other
        # non-list value is already reported as "must be a list".
        problems.append("it defines no checks")
    if problems:
        raise RequirementsFileError(f"requirements file {requirements_path}: {'; '.join(problems)}")
    return cast(list[Any], checks)


def _evaluate_check(
    spatial: dict[str, Any],
    check: Any,
    run_dir: Path,
    timeout: float = 30.0,
    position: int | None = None,
) -> dict[str, Any]:
    """Evaluate one requirement entry; a malformed entry fails alone.

    This is the single boundary that keeps the ADR 0021/0022 promise: whatever
    goes wrong inside one check (a missing key, a wrong shape, a feature
    without the property the check needs, a kernel error) becomes a
    ``status: "fail"`` record with an ``error`` for that check, and the
    remaining checks still evaluate. Individual evaluators add more specific
    messages where they can; this guard is what makes the promise hold for
    the cases nobody anticipated.

    ``position`` is the entry's index in the requirements file. It names an
    entry that has no ``id`` (``check[<position>]``) so the record can still
    be listed in ``failed``.

    Raises :class:`UnsupportedCheckType` for an unknown ``type``.
    """

    fallback_id = f"check[{position}]" if position is not None else "check[?]"
    if not isinstance(check, dict):
        return {
            "id": fallback_id,
            "type": None,
            "status": "fail",
            "error": f"check must be a mapping, got {type(check).__name__}: {check!r}",
        }
    missing = [key for key in ("id", "type") if key not in check]
    if missing:
        return {
            "id": check.get("id", fallback_id),
            "type": check.get("type"),
            "status": "fail",
            "error": f"check is missing required key(s) {missing}",
        }
    try:
        invalid = _validate_check(check)
        if invalid is not None:
            return {"id": check["id"], "type": check["type"], "status": "fail", "error": invalid}
        return _dispatch_check(spatial, check, run_dir, timeout)
    except UnsupportedCheckType:
        raise
    except SpatialFactsError as exc:
        # The message already names spatial.json; the generic prefix would hide it.
        return {"id": check["id"], "type": check["type"], "status": "fail", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - deliberate per-check boundary
        detail = f"missing key {exc.args[0]!r}" if isinstance(exc, KeyError) and exc.args else str(exc)
        return {
            "id": check["id"],
            "type": check["type"],
            "status": "fail",
            "error": f"could not evaluate check ({type(exc).__name__}): {detail}",
        }


def _dispatch_check(
    spatial: dict[str, Any], check: dict[str, Any], run_dir: Path, timeout: float = 30.0
) -> dict[str, Any]:
    """Route a requirement entry to its evaluator."""

    check_type = check["type"]
    if check_type in ("dimension", "topology"):
        return _check_scalar_target(spatial, check)
    if check_type == "clearance":
        if check.get("method") == "exact":
            return _check_exact_clearance(run_dir, check)
        return _check_clearance(spatial, check)
    if check_type == "feature_count":
        return _check_feature_count(spatial, check)
    if check_type == "feature_dimension":
        return _check_feature_dimension(spatial, check)
    if check_type == "feature_alignment":
        return _check_feature_alignment(spatial, check)
    if check_type == "interference":
        return _check_interference(spatial, check, run_dir)
    if check_type == "center_of_mass":
        return _check_center_of_mass(spatial, check)
    if check_type == "stability":
        return _check_stability(spatial, check)
    if check_type == "view_cone":
        return _check_view_cone(spatial, check)
    if check_type == "bend":
        return _check_bend(run_dir, check, spatial)
    if check_type == "manufacturability":
        return evaluate_manufacturability(spatial, check)
    if check_type == "parametric":
        return _check_parametric(run_dir, check, timeout)
    raise UnsupportedCheckType(f"unsupported check type {check_type!r}")


def _run_relative(path: Path, run_dir: Path) -> str:
    """Return a stable path label for reports.

    The report is stored inside the run directory, so relative artifact paths
    are easier for agents and humans to scan than absolute temporary paths.
    """

    try:
        return path.relative_to(run_dir).as_posix()
    except ValueError:
        return str(path)


def _existing_artifacts(run_dir: Path) -> list[tuple[str, Path]]:
    """List relevant artifacts that already exist for this run.

    Rendering is a separate command. The evaluator records visual artifacts only
    when they exist so `evaluate` remains useful before and after `render`.
    """

    candidates = [
        ("diagnostics", run_dir / "diagnostics.json"),
        ("spatial", run_dir / "spatial.json"),
        ("checks", run_dir / "checks.json"),
        ("contact_sheet", run_dir / "views" / "contact.png"),
        ("render_manifest", run_dir / "views" / "render_manifest.json"),
    ]
    return [(label, path) for label, path in candidates if path.exists()]


def _write_report(run_dir: Path, payload: dict[str, Any]) -> Path:
    """Write the concise Markdown report agents use for convergence context."""

    status = payload["status"].upper()
    lines = [
        "# CAD Agent Run Report",
        "",
        f"Status: {status}",
        f"Checks: {payload['passed']}/{payload['total']} passed",
        "",
    ]

    failed_checks = [check for check in payload["checks"] if check["status"] != "pass"]
    if failed_checks:
        lines.extend(["## Failed Checks", ""])
        for check in failed_checks:
            lines.extend(
                [
                    f"- {check['id']} ({check['type']})",
                    f"  observed: {check.get('observed')}",
                    f"  expected: {check.get('expected')}",
                ]
            )
            if "tolerance" in check:
                lines.append(f"  tolerance: {check['tolerance']}")
            # The error is usually the whole explanation for a failed check
            # (unresolved target, malformed entry), so the agent must see it.
            if check.get("error"):
                lines.append(f"  error: {check['error']}")
        lines.append("")
    else:
        lines.extend(["## Failed Checks", "", "None.", ""])

    lines.extend(["## Artifacts", ""])
    for label, path in _existing_artifacts(run_dir):
        lines.append(f"- {label}: {_run_relative(path, run_dir)}")
    lines.append("")

    report_path = run_dir / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def sweep_run(run_dir: Path, requirements_path: Path, timeout: float = 30.0) -> dict[str, Any]:
    """Evaluate only the ``parametric`` checks in a requirements file.

    A focused, read-mostly view that runs each parametric sweep and reports the
    aggregate verdicts without rewriting ``checks.json`` (which ``evaluate``
    owns).

    Raises :class:`RequirementsFileError` for a file :func:`load_checks`
    rejects, or one with no ``parametric`` check: a sweep that ran nothing
    must not pass (ADR 0069).
    """

    parametric = [
        (position, check)
        for position, check in enumerate(load_checks(requirements_path))
        if isinstance(check, dict) and check.get("type") == "parametric"
    ]
    if not parametric:
        raise RequirementsFileError(
            f"requirements file {requirements_path} defines no parametric checks; cadx sweep has nothing to run"
        )
    # A parametric check reads each set's own spatial.json, never the base
    # run's, so no spatial facts are loaded here.
    sweeps = [_evaluate_check({}, check, run_dir, timeout, position) for position, check in parametric]
    failed = [sweep["id"] for sweep in sweeps if sweep["status"] != "pass"]
    return {"status": "pass" if not failed else "fail", "sweeps": sweeps, "failed": failed}


def evaluate_run(run_dir: Path, requirements_path: Path, timeout: float = 30.0) -> dict[str, Any]:
    """Evaluate ``requirements.yaml`` against a run's spatial facts.

    Raises :class:`RequirementsFileError` (a ``ValueError``) before anything
    is written when :func:`load_checks` rejects the file (ADR 0069).
    """

    spatial = read_json(run_dir / "spatial.json")
    checks = load_checks(requirements_path)
    results = [_evaluate_check(spatial, check, run_dir, timeout, position) for position, check in enumerate(checks)]
    failed = [result["id"] for result in results if result["status"] != "pass"]

    payload = {
        "schema_version": "1.0",
        "status": "pass" if not failed else "fail",
        "passed": len(results) - len(failed),
        "total": len(results),
        "failed": failed,
        "checks": results,
    }
    write_json(run_dir / "checks.json", payload)
    report_path = _write_report(run_dir, payload)
    return {
        "status": payload["status"],
        "passed": payload["passed"],
        "total": payload["total"],
        "failed": failed,
        "checks_path": str(run_dir / "checks.json"),
        "report_path": str(report_path),
    }
