"""Checks on published features: ``feature_count``, ``feature_dimension``,
and ``feature_alignment`` (ADR 0059).
"""

from __future__ import annotations

from math import acos, degrees, sqrt
from typing import Any

from cadx.check_refs import numeric_expectation, numeric_status, spatial_list, unit_vector
from cadx.shared import require_vector3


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

    features = spatial_list(spatial, "features")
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


def check_feature_count(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Count the selected features against ``equals``/``min``/``max`` (ADR 0059)."""

    selected = _select_features(spatial, _feature_selector(check))
    return {
        "id": check["id"],
        "type": "feature_count",
        "status": "pass" if numeric_status(len(selected), check) else "fail",
        "observed": len(selected),
        "expected": numeric_expectation(check),
    }


def check_feature_dimension(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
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
        "expected": numeric_expectation(check),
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
    passed = bool(values) and all(numeric_status(value, check) for value in values)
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
    axis_a = unit_vector(require_vector3(feature_a["axis"], f"feature {feature_a.get('id')!r} axis"))
    axis_b = unit_vector(require_vector3(feature_b["axis"], f"feature {feature_b.get('id')!r} axis"))

    dot = min(1.0, max(-1.0, abs(sum(a * b for a, b in zip(axis_a, axis_b, strict=True)))))
    angle = degrees(acos(dot))

    between = [b - a for a, b in zip(center_a, center_b, strict=True)]
    along = sum(component * axis for component, axis in zip(between, axis_a, strict=True))
    perpendicular_squared = sum(component * component for component in between) - along * along
    offset = sqrt(max(perpendicular_squared, 0.0))
    return offset, angle


def check_feature_alignment(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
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
