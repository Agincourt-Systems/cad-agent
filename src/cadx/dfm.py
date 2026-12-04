"""Laser/sheet manufacturability (DFM) rules.

Implements the spec's ``manufacturability`` requirement type as deterministic,
pure-Python rules over ``spatial.json`` features and object bounding boxes. No CAD
kernel is needed: a hole's diameter, a feature's center and axis, and the owning
object's bounding box are enough to flag the common laser/waterjet DFM violations
a shop like SendCutSend rejects — undersized holes, holes/slots too close to an
edge or to each other, and (for published ``bend`` features) minimum bend
radius, hole-to-bend distance, and minimum flange length.

Each rule's limit is either an explicit absolute ``min`` or ``factor * thickness``
(defaulting to the per-rule factor in ``DEFAULT_FACTORS``); thickness defaults to
the owning object's smallest bounding-box dimension. A rule whose features are
absent (e.g. no ``slot`` or ``bend`` features) simply contributes no violations.

Note on bends: the bend rules (``min_bend_radius``, ``hole_to_bend``,
``min_flange``) read ``kind="bend"`` features from ``spatial.json``, not
``bends.json``. ``publish_sheet_metal`` publishes one such feature per bend
(ADR 0033), so the rules bind on any part built through the sheet-metal API; a
hand-modelled bent part needs its bends published with ``publish_feature``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from itertools import pairwise, product
from math import floor, sqrt
from typing import Any

from cadx.shared import object_index, point_segment_distance, require_vector3, spatial_list


# Default rule limits as a multiple of material thickness.
#
# ``min_bend_radius`` defaults to 1.0 t: a deliberately conservative generic
# floor for a design that declares no verified press-brake radius. Real fab
# houses form tighter (SendCutSend verifies 0.81 mm inside radius on 2.29 mm
# 5052, ~0.35 t); a design working to a shop's published radius table opts into
# that tighter radius with an explicit ``min`` on the rule (ADR 0043, D-021). The
# default is never silently weakened — ``min`` (including ``min: 0`` to disable)
# always wins in ``_limit``.
#
# ``min_flange`` defaults to 4.0 t: a widely cited press-brake rule of thumb for
# the minimum formable leg (roughly half an ~8 t air-bend die opening plus the
# bend radius). A flange shorter than this has nothing for the tooling to grip,
# so the bend will not form cleanly. Conservative and overridable by ``min``.
DEFAULT_FACTORS = {
    "min_hole_diameter": 1.0,
    "min_slot_width": 1.0,
    "min_web": 1.0,
    "hole_to_edge": 1.0,
    "min_bend_radius": 1.0,
    "hole_to_bend": 2.0,
    "min_flange": 4.0,
}

# Kinds the hole rules measure. A ``cylindrical_boss`` is material, not a cut,
# so it is not among them; a blind hole is a ``cylindrical_hole`` (ADR 0066).
_HOLE = "cylindrical_hole"
_EDGE_KINDS = {_HOLE, "slot"}
# A countersink or bore chamfer (ADR 0073); never measured itself, it only
# widens the bore its ``countersink_of`` names (ADR 0079).
_COUNTERSINK = "conical_hole"


def _owning_object(index: dict[str, dict[str, Any]], feature: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve ``feature['source_object']`` (``obj.<label>``) to its object dict."""

    source = feature.get("source_object")
    if not isinstance(source, str) or not source.startswith("obj."):
        return None
    return index.get(source.split(".", 1)[1])


def _axis_index(feature: dict[str, Any]) -> int:
    """Dominant axis of the feature's axis vector (default z when absent)."""

    axis = feature.get("axis")
    if not isinstance(axis, (list, tuple)) or len(axis) != 3:
        return 2
    return max(range(3), key=lambda index: abs(axis[index]))


def _half_extent(feature: dict[str, Any]) -> float:
    """Radius of a hole or half-width of a slot (its narrow dimension)."""

    kind = feature.get("kind")
    if kind == _HOLE and feature.get("diameter") is not None:
        return float(feature["diameter"]) / 2.0
    if kind == "slot" and feature.get("width") is not None:
        return float(feature["width"]) / 2.0
    return 0.0


def _half_extent_along(feature: dict[str, Any], axis: int) -> float:
    """Half-extent of a feature along a specific in-plane axis.

    A hole is circular, so its half-extent is the radius along every axis. A
    detected slot is elongated along its ``axis`` (the inspector records the
    unit elongation direction there) with ``length`` along that direction and
    ``width`` across it. An obround reaches ``(length - width) / 2 * |u| +
    width / 2`` along a coordinate axis, where ``u`` is that component of the
    unit direction: ``length / 2`` along the slot, ``width / 2`` across it,
    and in between for a slot that runs diagonally (detected in any pose
    since LOG 2026-12-02, D15).
    """

    kind = feature.get("kind")
    if kind == _HOLE and feature.get("diameter") is not None:
        return float(feature["diameter"]) / 2.0
    if kind == "slot":
        length, width = feature.get("length"), feature.get("width")
        direction = _slot_direction(feature)
        if direction is not None and length is not None and width is not None:
            return (float(length) - float(width)) / 2.0 * abs(direction[axis]) + float(width) / 2.0
        # A slot along a principal axis, or one without a usable direction:
        # the exact half length or half width, as before the diagonal case.
        if axis == _axis_index(feature) and length is not None:
            return float(length) / 2.0
        if width is not None:
            return float(width) / 2.0
    return 0.0


def _slot_direction(feature: dict[str, Any]) -> list[float] | None:
    """Unit elongation direction of a slot that runs off the coordinate axes.

    ``None`` for a direction along X, Y, or Z (within 1e-9), so those slots
    keep the exact ``length / 2`` and ``width / 2`` their records always gave,
    and for an ``axis`` that is absent, not three numbers, or zero.
    """

    axis = feature.get("axis")
    if not isinstance(axis, (list, tuple)) or len(axis) != 3:
        return None
    if any(isinstance(component, bool) or not isinstance(component, (int, float)) for component in axis):
        return None
    norm = sqrt(sum(float(component) ** 2 for component in axis))
    if not norm > 0.0 or norm == float("inf"):
        return None
    unit = [float(component) / norm for component in axis]
    if max(abs(component) for component in unit) >= 1.0 - 1e-9:
        return None
    return unit


def _thickness_axis(obj: dict[str, Any]) -> int | None:
    """The sheet's thickness axis: the owning object's thinnest bbox dimension."""

    size = obj.get("bbox", {}).get("size")
    if not size:
        return None
    return min(range(3), key=lambda axis: size[axis])


def _sheet_meta(obj: dict[str, Any] | None) -> dict[str, Any]:
    """The owning object's ``sheet`` metadata block (ADR 0050), or ``{}``.

    ``publish_sheet_metal`` serializes ``{"blank_length", "blank_width",
    "thickness"}`` for every part built through the sheet-metal API, so the DFM
    rules can read the flat blank's true dimensions without explicit check
    parameters. A non-sheet part (or a pre-ADR-0050 record) has no block and
    every caller falls back to its previous behavior.
    """

    if obj is None:
        return {}
    metadata = obj.get("metadata")
    if not isinstance(metadata, dict):
        return {}
    sheet = metadata.get("sheet")
    return sheet if isinstance(sheet, dict) else {}


def _resolve_thickness(check: dict[str, Any], obj: dict[str, Any] | None) -> float | None:
    """Resolve material thickness: explicit ``check['thickness']``, the owning
    object's ``sheet`` metadata (ADR 0050), or its smallest bounding-box
    dimension.

    The bbox fallback is a last resort and is WRONG for folded sheet parts —
    their smallest bbox dimension is usually the strip width, not the sheet
    thickness (the trap ADR 0033 documented). The sheet metadata, recorded at
    authoring time, therefore takes precedence over the bbox whenever present.
    """

    if check.get("thickness") is not None:
        return float(check["thickness"])
    sheet_thickness = _sheet_meta(obj).get("thickness")
    if sheet_thickness is not None:
        return float(sheet_thickness)
    if obj is not None:
        size = obj.get("bbox", {}).get("size")
        if size:
            return float(min(size))
    return None


def _limit(rule: dict[str, Any], thickness: float | None) -> float | None:
    """Resolve a rule's limit: absolute ``min`` or ``factor * thickness``."""

    if rule.get("min") is not None:
        return float(rule["min"])
    if thickness is None:
        return None
    factor = rule.get("factor", DEFAULT_FACTORS.get(rule["rule"], 1.0))
    return float(factor) * thickness


def _edge_clearance(feature: dict[str, Any], obj: dict[str, Any]) -> float | None:
    """Smallest in-plane gap from a feature's edge to the owning object's edge.

    The in-plane axes are the two that are not the part's thickness axis (derived
    from the owning object's bounding box, not the feature's own axis — a detected
    slot's ``axis`` is its elongation direction, not the through axis). The
    feature's half-extent along each in-plane axis is subtracted, so a slot is
    measured by its length along its long axis and its width across it.
    """

    bbox = obj.get("bbox", {})
    bbox_min = bbox.get("min")
    bbox_max = bbox.get("max")
    center = feature.get("center")
    thickness_axis = _thickness_axis(obj)
    if not bbox_min or not bbox_max or not center or thickness_axis is None:
        return None
    clearances = [
        min(center[axis] - bbox_min[axis], bbox_max[axis] - center[axis]) - _half_extent_along(feature, axis)
        for axis in range(3)
        if axis != thickness_axis
    ]
    return min(clearances) if clearances else None


def _flat_edge_clearance(
    feature: dict[str, Any], blank_length: float, blank_width: float
) -> float | None:
    """In-plane gap from a feature's edge to the FLAT-pattern blank outline.

    Used when a sheet-metal manufacturability check declares ``frame: flat`` (ADR
    0044): the folded object's bounding box does not describe the flat blank, so a
    hole authored in flat-pattern coordinates (to be seen by ``hole_to_bend``) must
    be edge-checked against the developed blank rectangle instead. The blank runs
    ``x in [0, blank_length]`` and ``y in [-blank_width/2, +blank_width/2]``, the
    same frame ``bend_chain`` lays the flat pattern and bend lines in; the thickness
    axis is z. The feature's half-extent along each in-plane axis is subtracted, so
    a slot is measured by its length along x and its width across y.
    """

    center = feature.get("center")
    if not isinstance(center, (list, tuple)) or len(center) < 2:
        return None
    x, y = float(center[0]), float(center[1])
    half_width = blank_width / 2.0
    return min(
        min(x - 0.0, blank_length - x) - _half_extent_along(feature, 0),
        min(y + half_width, half_width - y) - _half_extent_along(feature, 1),
    )


# Two holes lie on one axis line when the perpendicular distance between their
# lines is at most this (mm). The inspector confirms a publication against a
# detected cylinder by axis line within its 0.05 mm dedup tolerance and keeps
# the publication's own centre, so a confirmed counterbore can be off by that
# much. Below it two holes are concentric to shop precision: no web exists
# between them, and any real merged-hole sliver comes from a far larger offset.
_SAME_AXIS_TOLERANCE = 0.05
# Two axial intervals share a wall when they overlap by more than this (mm);
# steps that only meet at a shoulder do not.
_WALL_OVERLAP_TOLERANCE = 1e-6


def _unit_axis(feature: dict[str, Any]) -> list[float] | None:
    """The feature's ``axis`` as a unit vector, or ``None`` when absent or zero.

    A present axis that is not three finite numbers raises ``ValueError``
    naming the feature (ADR 0072).
    """

    if feature.get("axis") is None:
        return None
    axis = require_vector3(feature["axis"], f"feature {feature.get('id')!r} axis")
    norm = sqrt(sum(component * component for component in axis))
    if norm == 0:
        return None
    return [component / norm for component in axis]


def _positive_float(value: Any) -> float | None:
    """``value`` as a float when it is a positive finite number, else ``None``."""

    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 < value < float("inf"):
        return None
    return float(value)


def _stated_thickness(check: dict[str, Any], obj: dict[str, Any] | None) -> float | None:
    """The material thickness someone stated (mm), or ``None``.

    The check's ``thickness``, else the owning object's sheet metadata (ADR
    0050). Unlike :func:`_resolve_thickness` it never falls back to the
    bounding box, whose smallest dimension is a channel's width, not its
    wall (ADR 0086, addendum 1).
    """

    for value in (check.get("thickness"), _sheet_meta(obj).get("thickness")):
        thickness = _positive_float(value)
        if thickness is not None:
            return thickness
    return None


def _axial_reach(feature: dict[str, Any], thickness: float | None = None) -> float | None:
    """How far a hole's cylinder reaches from its ``center`` along its axis (mm).

    The span is ``length`` for a through hole and ``depth`` otherwise (ADR
    0086). A through hole with no ``length`` spans ``thickness``, the stated
    material thickness, when that is given (addendum 1). A detected hole's
    center is the middle of its cylinder, so the reach is half the span. A
    publication keeps the center its author gave, which may sit on either
    face of the wall, so its reach is the whole span: ``center ± span`` then
    contains the cylinder wherever the center is. ``None`` when no span that
    is a positive finite number is known.
    """

    through = feature.get("through")
    span = _positive_float(feature.get("length" if through else "depth"))
    if span is None:
        if not through or thickness is None:
            return None
        span = thickness
    return span / 2.0 if feature.get("detected") else span


class _WebEnd:
    """One feature as ``min_web`` measures it, computed once per feature.

    ``center`` is ``None`` when the record has none; ``unit`` and ``reach``
    are set only for a ``cylindrical_hole`` (a slot's ``axis`` is its length
    direction, not a through axis). ``thickness`` is the stated material
    thickness of the owning object, if any (:func:`_stated_thickness`). Raises ``ValueError`` naming the feature
    for a present center or hole axis that is not three finite numbers (ADR
    0072).
    """

    __slots__ = ("center", "half_extent", "note", "reach", "unit")

    def __init__(
        self, feature: dict[str, Any], countersinks: dict[str, dict[str, Any]], thickness: float | None = None
    ) -> None:
        measured, self.note = _at_surface(feature, countersinks)
        self.half_extent = _half_extent(measured)
        self.center: list[float] | None = None
        if feature.get("center"):
            self.center = require_vector3(feature["center"], f"feature {feature.get('id')!r} center")
        is_hole = feature.get("kind") == _HOLE
        self.unit = _unit_axis(feature) if is_hole else None
        self.reach = _axial_reach(feature, thickness) if is_hole else None


def _web_gap(end_a: _WebEnd, end_b: _WebEnd) -> float | None:
    """The web between two features with centers (mm), or ``None`` for no web.

    ADR 0086. Two holes with parallel axes on one axis line have no web: they
    are steps of one hole or one drilling through several walls. Two holes
    with parallel axes that both record an axial reach have a web only where
    their cylinders share a height, and it is measured between the axis
    lines. Every other pair is measured between centers.
    """

    assert end_a.center is not None and end_b.center is not None
    delta = [b - a for a, b in zip(end_a.center, end_b.center, strict=True)]
    distance_squared = sum(d * d for d in delta)
    unit_a, unit_b = end_a.unit, end_b.unit
    # The inspector's parallel test (``inspector._axes_parallel``).
    if unit_a is not None and unit_b is not None and abs(sum(a * b for a, b in zip(unit_a, unit_b, strict=True))) >= 1 - 1e-4:
        alongs = [abs(sum(d * u for d, u in zip(delta, unit, strict=True))) for unit in (unit_a, unit_b)]
        offsets = [sqrt(max(distance_squared - along * along, 0.0)) for along in alongs]
        if max(offsets) <= _SAME_AXIS_TOLERANCE:
            return None
        if end_a.reach is not None and end_b.reach is not None:
            if end_a.reach + end_b.reach - min(alongs) <= _WALL_OVERLAP_TOLERANCE:
                return None
            # The two axes agree to 1e-4, so the offsets do too; the smaller
            # one is the smaller web.
            return min(offsets) - end_a.half_extent - end_b.half_extent
    return sqrt(distance_squared) - end_a.half_extent - end_b.half_extent


def _countersinks(features: list[Any]) -> dict[str, dict[str, Any]]:
    """The widest countersink of each bore, keyed by the bore's id (ADR 0079).

    ``features`` is every feature of ``spatial.json``, not the check's
    selection: the cone belongs to the hole's geometry even when a ``kind``
    filter or ``exclude_detected`` leaves it unselected. A cone without
    ``diameter_major`` is skipped.
    """

    widest: dict[str, dict[str, Any]] = {}
    for feature in features:
        if feature.get("kind") != _COUNTERSINK:
            continue
        bore_id = feature.get("countersink_of")
        if not isinstance(bore_id, str) or feature.get("diameter_major") is None:
            continue
        current = widest.get(bore_id)
        if current is None or float(feature["diameter_major"]) > float(current["diameter_major"]):
            widest[bore_id] = feature
    return widest


def _at_surface(
    feature: dict[str, Any], countersinks: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The feature as the hole-position rules measure it (ADRs 0079, 0083).

    Returns ``(measured, note)``. For a ``cylindrical_hole`` with a countersink
    wider than its bore, ``measured`` is a copy whose ``diameter`` is the
    countersink's ``diameter_major`` (mm) and ``note`` is the
    ``{"feature", "countersink", "diameter"}`` entry for the violation's
    ``countersinks`` list. Otherwise the feature itself and ``None``.
    """

    bore_id = feature.get("id")
    if feature.get("kind") != _HOLE or feature.get("diameter") is None or not isinstance(bore_id, str):
        return feature, None
    cone = countersinks.get(bore_id)
    if cone is None:
        return feature, None
    major = float(cone["diameter_major"])
    if major <= float(feature["diameter"]):
        return feature, None
    note = {"feature": bore_id, "countersink": cone.get("id"), "diameter": major}
    return {**feature, "diameter": major}, note


def _violation(
    rule: str, features: list[str], observed: float, limit: float, notes: Sequence[dict[str, Any] | None] = ()
) -> dict[str, Any]:
    record: dict[str, Any] = {"rule": rule, "features": features, "observed": observed, "limit": limit}
    countersinks = [note for note in notes if note is not None]
    if countersinks:
        # Only when a countersink was used, so other violations keep their keys.
        record["countersinks"] = countersinks
    return record


def _rule_min_size(rule, features, index, check, kind, prop):
    """min_hole_diameter / min_slot_width: a feature's size below the limit."""

    violations = []
    for feature in features:
        if feature.get("kind") != kind or feature.get(prop) is None:
            continue
        limit = _limit(rule, _resolve_thickness(check, _owning_object(index, feature)))
        if limit is None:
            continue
        observed = float(feature[prop])
        if observed < limit:
            violations.append(_violation(rule["rule"], [feature["id"]], observed, limit))
    return violations


def _rule_hole_to_edge(rule, features, index, check, countersinks):
    """A hole/slot closer to an edge than the limit.

    Default frame: the owning object's bounding box (the folded solid for a
    sheet-metal part). When the check declares ``frame: flat`` with the developed
    blank extent (``blank_length``/``blank_width``), edge distance is measured
    against the flat-pattern blank instead (ADR 0044), so this rule is coherent
    with ``hole_to_bend`` — which already works in the flat frame — on a bent part.
    Non-``flat`` checks are byte-identical to the pre-ADR-0044 behaviour.

    ADR 0050: the blank extent may come from the check (explicit, wins) or from
    each feature's owning object's ``sheet`` metadata, which
    ``publish_sheet_metal`` records at authoring time. ``frame: flat`` alone is
    therefore enough for parts built through the sheet-metal API. A feature
    whose object offers no extents at all (a plain part in the same check) falls
    back to the object-bbox measurement — for a flat plate the bbox IS the
    blank, so a mixed sheet/plain check stays coherent.

    ADR 0079: a countersunk hole is measured at its countersink's
    ``diameter_major`` in either frame.
    """

    check_length = check.get("blank_length")
    check_width = check.get("blank_width")
    flat_frame = check.get("frame") == "flat"

    violations = []
    for feature in features:
        if feature.get("kind") not in _EDGE_KINDS:
            continue
        obj = _owning_object(index, feature)
        measured, note = _at_surface(feature, countersinks)
        blank_length = blank_width = None
        if flat_frame:
            sheet = _sheet_meta(obj)
            blank_length = check_length if check_length is not None else sheet.get("blank_length")
            blank_width = check_width if check_width is not None else sheet.get("blank_width")
        if blank_length is not None and blank_width is not None:
            # Flat-frame clearance needs no folded bbox; thickness still resolves
            # from the check (explicit), the sheet metadata, or the owning object.
            clearance = _flat_edge_clearance(measured, float(blank_length), float(blank_width))
        else:
            if obj is None:
                continue
            clearance = _edge_clearance(measured, obj)
        limit = _limit(rule, _resolve_thickness(check, obj))
        if clearance is None or limit is None:
            continue
        if clearance < limit:
            violations.append(_violation(rule["rule"], [feature["id"]], clearance, limit, [note]))
    return violations


# An object with fewer holes and slots than this has every pair tested.
_WEB_INDEX_MIN = 32
# A cell index beyond this is not exact in a float, so neighbours could land
# cells apart; such a group has every pair tested instead.
_WEB_INDEX_MAX_CELL = 2.0**40
_NEIGHBOUR_CELLS = tuple(product((-1, 0, 1), repeat=3))


def _groups_by_source(features: list[dict[str, Any]]) -> list[list[int]]:
    """Positions of the features of each named owning object.

    Groups are in order of their first feature and positions ascend within
    a group. A feature whose ``source_object`` is ``None`` is in no group:
    two unsourced features are not necessarily on the same part. Sources are
    compared with ``==``, so one that cannot be a dict key (a list, from a
    hand-written ``spatial.json``) still groups with its equals.
    """

    groups: list[list[int]] = []
    hashed: dict[Any, list[int]] = {}
    unhashed: list[tuple[Any, list[int]]] = []
    for position, feature in enumerate(features):
        source = feature.get("source_object")
        if source is None:
            continue
        try:
            members = hashed.get(source)
            hashable = True
        except TypeError:
            members = next((found for other, found in unhashed if other == source), None)
            hashable = False
        if members is None:
            members = []
            groups.append(members)
            if hashable:
                hashed[source] = members
            else:
                unhashed.append((source, members))
        members.append(position)
    return groups


def _web_candidates(members: list[int], ends: dict[int, _WebEnd], limit: float) -> Iterator[tuple[int, int]]:
    """Pairs ``(i, j)``, ``i < j``, of ``members`` that can violate ``limit``.

    ``members`` ascend and every one has a center. The pairs come in
    ascending ``(i, j)`` order and include every pair for which
    :func:`_web_gap` is below ``limit``; the caller tests each exactly.

    A violation bounds the distance ``d`` between the two centers. Let ``R``
    be the largest half extent and ``H`` the largest axial reach in the
    group. Measured between centers, ``d < limit + 2R``. Measured between
    axis lines, the offset from one axis is below ``limit + 2R`` and the
    distance along the other is below ``2H``; the two axes agree to 1e-4 in
    their dot product, so the two along-distances differ by at most
    ``0.0142 d``, and ``d < (limit + 2R + 2H) / 0.9858``. A grid of cells
    that wide (divided by 0.98, for rounding) holds every such pair in
    adjacent cells.
    """

    count = len(members)
    half_extent = max(ends[position].half_extent for position in members)
    reach = max((ends[position].reach or 0.0) for position in members)
    cutoff = (limit + 2.0 * half_extent + 2.0 * reach) / 0.98
    if cutoff <= 0.0:
        return
    cells: dict[tuple[int, int, int], list[int]] = {}
    # Written as ``<`` tests so that a NaN or infinite cutoff, and a cell
    # index too large to be exact, all take the full scan.
    usable = count >= _WEB_INDEX_MIN and cutoff < float("inf")
    if usable:
        for position in members:
            center = ends[position].center
            assert center is not None
            scaled = [component / cutoff for component in center]
            if not all(abs(value) < _WEB_INDEX_MAX_CELL for value in scaled):
                usable = False
                break
            cells.setdefault((floor(scaled[0]), floor(scaled[1]), floor(scaled[2])), []).append(position)
    if not usable:
        for first in range(count):
            for second in range(first + 1, count):
                yield members[first], members[second]
        return
    for cell, inside in cells.items():
        nearby = [
            other
            for dx, dy, dz in _NEIGHBOUR_CELLS
            for other in cells.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ())
        ]
        nearby.sort()
        for position in inside:
            for other in nearby:
                if other > position:
                    yield position, other


def _rule_min_web(rule, features, index, check, countersinks):
    """Two features on the same object whose edges are closer than the limit.

    A countersunk hole's edge is its countersink's surface edge (ADR 0079).
    Two holes are measured between their axis lines where they share a wall,
    and holes on one axis line or in different walls have no web (ADR 0086,
    :func:`_web_gap`). Only pairs close enough to violate are tested
    (:func:`_web_candidates`); the violations are those of testing every
    pair, in the same order.
    """

    relevant = [feature for feature in features if feature.get("kind") in _EDGE_KINDS]
    found: list[tuple[int, int, dict[str, Any]]] = []
    for members in _groups_by_source(relevant):
        # A feature alone on its object is never paired, so never validated.
        if len(members) < 2:
            continue
        owner = _owning_object(index, relevant[members[0]])
        thickness = _stated_thickness(check, owner)
        ends = {position: _WebEnd(relevant[position], countersinks, thickness) for position in members}
        centered = [position for position in members if ends[position].center is not None]
        if len(centered) < 2:
            continue
        limit = _limit(rule, _resolve_thickness(check, owner))
        if limit is None:
            continue
        for i, j in _web_candidates(centered, ends, limit):
            end_a, end_b = ends[i], ends[j]
            gap = _web_gap(end_a, end_b)
            if gap is not None and gap < limit:
                ids = [relevant[i]["id"], relevant[j]["id"]]
                found.append((i, j, _violation(rule["rule"], ids, gap, limit, [end_a.note, end_b.note])))
    # Groups interleave in the feature list; the full scan reported in (i, j) order.
    found.sort(key=lambda entry: entry[:2])
    return [violation for _, _, violation in found]


def _bend_position(feature: dict[str, Any]) -> float | None:
    """Developed-axis position (x) of a bend line in the flat-pattern frame.

    Bends published by ``publish_sheet_metal`` (ADR 0033) run across the blank
    width along the local y with a midpoint ``center`` at ``[bend_x, y_mid, 0]``,
    so the developed (flange) axis is x and the bend's position is ``center[0]``.
    Falls back to the midpoint of the 2D ``line`` endpoints when no center is
    published. Returns ``None`` when neither locates the bend.
    """

    center = feature.get("center")
    if isinstance(center, (list, tuple)) and len(center) >= 1:
        try:
            return float(center[0])
        except (TypeError, ValueError):
            pass
    line = feature.get("line")
    if isinstance(line, (list, tuple)) and len(line) == 2:
        try:
            return (float(line[0][0]) + float(line[1][0])) / 2.0
        except (TypeError, ValueError, IndexError):
            return None
    return None


def _rule_min_flange(rule, features, index, check, countersinks):
    """Every flange along a bent strip must be long enough to form (D-022).

    A flange is the strip of blank between two consecutive *boundaries* measured
    along the developed (flange) axis x: the boundaries are the leading blank edge
    (``x = 0``), each bend line (sorted by developed position), and the trailing
    blank edge (``x = blank_length``). Each segment's length must clear the limit.
    A segment bounded by two bends is the **interior web** of a U-channel (cited
    naming both bends); a segment bounded by a blank edge is an **outer flange**
    (cited naming the one bend).

    ``blank_length`` (the developed length) resolves per owning object: an
    explicit rule parameter wins, else the object's ``sheet`` metadata block
    (ADR 0050) recorded by ``publish_sheet_metal``. Only when neither exists —
    a hand-published bend on a part that never went through the sheet-metal
    API — does the rule fall back to the ADR 0043 subset: interior webs only
    (bend-to-bend, needing no blank edge), outer flanges skipped.
    """

    # Group bend features by their owning object: flanges only make sense within a
    # single blank, and one run may publish several sheet-metal parts.
    by_object: dict[str, list[dict[str, Any]]] = {}
    for feature in features:
        if feature.get("kind") != "bend":
            continue
        position = _bend_position(feature)
        if position is None:
            continue
        source = feature.get("source_object")
        by_object.setdefault(source if isinstance(source, str) else "", []).append(
            {"id": feature.get("id"), "position": position, "feature": feature}
        )

    rule_blank_length = rule.get("blank_length")

    violations = []
    for bends in by_object.values():
        bends.sort(key=lambda entry: entry["position"])
        # A rule limit is resolved per owning object (thickness may differ), using
        # the same absolute-``min`` / ``factor * thickness`` forms as every rule.
        owning = _owning_object(index, bends[0]["feature"])
        limit = _limit(rule, _resolve_thickness(check, owning))
        if limit is None:
            continue
        # ADR 0050: the developed length comes from the rule (explicit, wins) or
        # from the owning object's sheet metadata, resolved per object so one
        # check covers several blanks of different lengths.
        blank_length = rule_blank_length
        if blank_length is None:
            blank_length = _sheet_meta(owning).get("blank_length")

        # Build the ordered boundary list: blank edge, each bend, blank edge. The
        # edges carry no feature id (``None``); a bend carries its id so a short
        # segment cites the bend(s) bounding it.
        boundaries: list[tuple[float, str | None]] = []
        if blank_length is not None:
            boundaries.append((0.0, None))
        boundaries.extend((entry["position"], entry["id"]) for entry in bends)
        if blank_length is not None:
            boundaries.append((float(blank_length), None))
        # Keep the list sorted by position so out-of-range bends (beyond the blank)
        # or an unsorted publish order cannot scramble the segment lengths.
        boundaries.sort(key=lambda item: item[0])

        for (start_pos, start_id), (end_pos, end_id) in pairwise(boundaries):
            length = end_pos - start_pos
            cited = [feature_id for feature_id in (start_id, end_id) if feature_id is not None]
            if not cited:
                continue  # Cannot happen (two edges never adjacent), but guard anyway.
            if length < limit:
                violations.append(_violation(rule["rule"], cited, length, limit))
    return violations


def _rule_min_bend_radius(rule, features, index, check, countersinks):
    """An explicitly published bend feature with an inside radius below the limit.

    The limit defaults to ``1.0 * thickness`` (``DEFAULT_FACTORS``), a conservative
    generic floor. A design working to a fab house's published radius table (e.g.
    SendCutSend's verified 0.81 mm inside radius on 2.29 mm 5052, below 1.0 t) MUST
    pass an explicit ``min`` on the rule to admit that verified tighter radius; the
    default is not silently weakened. ``min: 0`` disables the rule (D-021)."""

    violations = []
    for feature in features:
        if feature.get("kind") != "bend":
            continue
        observed = feature.get("inside_radius", feature.get("radius"))
        if observed is None:
            continue
        limit = _limit(rule, _resolve_thickness(check, _owning_object(index, feature)))
        if limit is None:
            continue
        if float(observed) < limit:
            violations.append(_violation(rule["rule"], [feature["id"]], float(observed), limit))
    return violations


def _rule_hole_to_bend(rule, features, index, check, countersinks):
    """A hole too close to a bend line on the same object.

    Operates on explicitly published ``bend`` features that carry a 2D ``line``
    (``[[x0, y0], [x1, y1]]``); the in-plane distance from the hole edge to that
    line must clear the limit. The hole ``center`` and the line are read in
    one frame, the flat pattern on a sheet part; ``frame`` is not consulted.

    ADR 0083: a countersunk hole's edge is its countersink's rim, as in
    ``hole_to_edge`` and ``min_web``.
    """

    bends = [feature for feature in features if feature.get("kind") == "bend" and feature.get("line")]
    holes = [feature for feature in features if feature.get("kind") == _HOLE]
    violations = []
    for hole in holes:
        center = hole.get("center")
        if not center:
            continue
        measured, note = _at_surface(hole, countersinks)
        for bend in bends:
            if hole.get("source_object") != bend.get("source_object"):
                continue
            line = bend["line"]
            distance = point_segment_distance(center, line[0], line[1]) - _half_extent(measured)
            limit = _limit(rule, _resolve_thickness(check, _owning_object(index, hole)))
            if limit is None:
                continue
            if distance < limit:
                violations.append(_violation(rule["rule"], [hole["id"], bend["id"]], distance, limit, [note]))
    return violations


# Each rule is called as ``(rule entry, selected features, objects by label,
# check, countersinks by bore id)`` and returns its violations. The three
# hole-position rules, ``hole_to_edge``, ``min_web`` (ADR 0079), and
# ``hole_to_bend`` (ADR 0083), read the countersinks.
RULES = {
    "min_hole_diameter": lambda rule, features, index, check, countersinks: _rule_min_size(
        rule, features, index, check, _HOLE, "diameter"
    ),
    "min_slot_width": lambda rule, features, index, check, countersinks: _rule_min_size(
        rule, features, index, check, "slot", "width"
    ),
    "hole_to_edge": _rule_hole_to_edge,
    "min_web": _rule_min_web,
    "min_bend_radius": _rule_min_bend_radius,
    "hole_to_bend": _rule_hole_to_bend,
    "min_flange": _rule_min_flange,
}


def evaluate_manufacturability(spatial: dict[str, Any], check: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a ``manufacturability`` requirement against spatial features.

    Optional ``object``/``kind`` filter the features considered. Each rule entry
    (`{rule, min?, factor?, severity?}`) produces zero or more violations; a
    ``severity: warn`` rule surfaces in ``warnings`` without failing the check.
    A rule entry whose ``rule`` is not a key of ``RULES`` fails the check with
    an ``error`` naming it; the known rules in the same check still run.

    ADR 0051 (D-029): ``exclude_detected: true`` drops every auto-detected feature
    (those the inspector tags ``detected: true``) from the selection before any
    rule runs — the downstream-requested ``detected: true`` exclusion. It lets an
    agent scope a check to authored/published features only, which is the escape
    hatch for a hole modelled as raw build123d geometry on a sheet part (no
    authored ``cylindrical_hole`` publication for the inspector's automatic
    suppression to gate on). With the key absent, behavior is byte-identical.

    Raises :class:`cadx.shared.SpatialFactsError` when the object or feature
    list of ``spatial`` is not a list; the evaluator reports it as the check's
    error.
    """

    index = object_index(spatial)
    features = spatial_list(spatial, "features")
    countersinks = _countersinks(features)
    object_filter = check.get("object")
    kind_filter = check.get("kind")
    exclude_detected = bool(check.get("exclude_detected"))
    selected = [
        feature
        for feature in features
        if (object_filter is None or feature.get("source_object") == object_filter)
        and (kind_filter is None or feature.get("kind") == kind_filter)
        and not (exclude_detected and feature.get("detected"))
    ]

    # The reported scalar thickness resolves against the check's object when
    # given, else the first owning object encountered (per-feature thickness is
    # still resolved per owning object inside each rule).
    reported_obj = None
    if isinstance(object_filter, str) and object_filter.startswith("obj."):
        reported_obj = index.get(object_filter.split(".", 1)[1])
    if reported_obj is None:
        for feature in selected:
            owner = _owning_object(index, feature)
            if owner is not None:
                reported_obj = owner
                break

    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    unknown: list[Any] = []
    for rule in check.get("rules", []):
        name = rule.get("rule") if isinstance(rule, dict) else None
        evaluator = RULES.get(name) if isinstance(name, str) else None
        if evaluator is None:
            # A rule the evaluator does not know (most often a typo) must not be
            # skipped: the check would pass with that rule never applied.
            unknown.append(name if name is not None else rule)
            continue
        severity = rule.get("severity", "fail")
        for found in evaluator(rule, selected, index, check, countersinks):
            found["severity"] = severity
            (warnings if severity == "warn" else violations).append(found)

    result = {
        "id": check["id"],
        "type": "manufacturability",
        "status": "fail" if violations or unknown else "pass",
        "material": check.get("material"),
        "thickness": _resolve_thickness(check, reported_obj),
        "violations": violations,
        "warnings": warnings,
    }
    if unknown:
        result["error"] = f"unknown rule(s) {unknown!r}; expected one of {sorted(RULES)}"
    return result
