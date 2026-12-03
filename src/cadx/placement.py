"""Assembly placement and mate resolution.

Turns declarative ``mate(...)`` specs into placements before any record or
export observes the geometry (ADRs 0014, 0024, 0025), and serializes the frames
that define each resolved mate (ADRs 0038, 0048, 0054). Split out of
``runner.py`` by ADR 0067.
"""

from __future__ import annotations

import difflib
from typing import Any

from cadx.shared import require_vector3, vector_from


def placement_rotation(placement: Any) -> list[list[float]] | None:
    """Return the 3x3 body→world rotation matrix ``R`` of a placement, or ``None``.

    The columns of ``R`` are the part's local unit basis vectors expressed in
    world coordinates. It is derived from the placement's orientation with
    build123d itself — a rotation-only ``Location((0,0,0), orientation)`` maps
    each local basis vector to its world image — so the Euler-XYZ-degrees
    convention (ADR 0014) can never drift from an independent hand-rolled matrix.

    Returns ``None`` when there is no usable rotation (a missing placement, a
    synthetic translation-only placement, or a build123d import failure); the
    caller then treats the rotation as identity. Used by ADR 0047 to rotate the
    world-axes inertia tensor back into the part's link (body) frame.
    """

    if placement is None:
        return None
    orientation = getattr(placement, "orientation", None)
    if orientation is None:
        # Synthetic dict/sequence placements are translation-only by design, so
        # there is no rotation to recover.
        return None
    try:
        from build123d import Location

        rotation = Location((0.0, 0.0, 0.0), orientation)
        # Column j is the world image of local unit axis j (origin is the zero
        # translation of ``rotation``, so no subtraction is needed).
        columns = []
        for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
            image = (rotation * Location(axis)).position
            columns.append([float(image.X), float(image.Y), float(image.Z)])
        # R[i][j] = column j's i-th component.
        return [[columns[j][i] for j in range(3)] for i in range(3)]
    except Exception:
        return None



def _apply_inverse_rotation(rotation: list[list[float]] | None, vector: list[float]) -> list[float]:
    """Rotate a world-frame direction into the local frame: ``Rᵀ · v``.

    ``rotation`` is a body→world matrix (columns are the local axes in world);
    its transpose maps world→body, so ``Rᵀ · v`` expresses the world direction
    ``v`` in the local frame. Translation is intentionally never applied — a
    direction/axis has no position (ADR 0048's rotation-only rule). ``None``
    (identity or translation-only placement) returns the vector unchanged.
    """

    if rotation is None:
        return [float(component) for component in vector]
    transposed = [[rotation[j][i] for j in range(3)] for i in range(3)]  # Rᵀ
    return [sum(transposed[i][k] * vector[k] for k in range(3)) for i in range(3)]



def placed_object(entry: dict[str, Any]) -> Any:
    """Return the published shape moved into its assembly placement, if any.

    Centralizing the placement transform here keeps bounding box, mass
    properties, exports, and STEP-backed feature detection all observing the
    *same* placed geometry, so cross-part checks (hole alignment, interference)
    reason in one assembly frame. Synthetic dict publications, unplaced
    objects, and empty shapes are returned unchanged. ADR 0015 reuses this
    helper so center of mass is reported in the same frame as the bounding box.

    Raises ``ValueError`` starting with ``object '<label>' placement`` when a
    placement is given and cannot be applied: an unrecognised form, a
    sequence or mapping on a shape, an object without ``located()``, or a
    ``located()`` that raises (ADR 0081). The shape is never silently left
    unplaced while ``spatial.json`` records the requested position.
    """

    obj = entry["object"]
    placement = entry.get("placement")
    if placement is None or isinstance(obj, dict):
        return obj
    name = f"object {entry['label']!r} placement"
    placement_position(placement, name)
    # build123d refuses to locate an empty shape; it is the same shape at
    # every position, so the unchanged object is the placed one.
    # ``is_null`` is a property in build123d 0.10; call it where it is a method.
    is_null = getattr(obj, "is_null", False)
    if (is_null() if callable(is_null) else is_null) is True:
        return obj
    if isinstance(placement, (list, tuple, dict)):
        raise ValueError(
            f"{name} {placement!r} cannot place a {type(obj).__name__}: a shape is placed by a "
            "build123d Location such as Pos(x, y, z) or Location((x, y, z), (rx, ry, rz)); "
            "list, tuple, and mapping placements apply to synthetic dict publications only"
        )
    located = getattr(obj, "located", None)
    if not callable(located):
        raise ValueError(
            f"{name} cannot be applied: a {type(obj).__name__} has no located() method; "
            "publish a build123d shape (for a BuildPart builder, its .part)"
        )
    try:
        return located(placement)
    except Exception as exc:
        raise ValueError(
            f"{name} {placement!r} could not be applied to the {type(obj).__name__} "
            f"({type(exc).__name__}: {exc})"
        ) from exc



# ADR 0081: the keys a placement mapping may carry, and the names an author
# is likely to use for them. ``difflib`` alone maps "translation" and
# "location" to "orientation", hence the explicit table.
_PLACEMENT_KEYS = ("position", "orientation")
_PLACEMENT_KEY_SYNONYMS = {
    "rotation": "orientation",
    "rot": "orientation",
    "angles": "orientation",
    "euler": "orientation",
    "pos": "position",
    "translation": "position",
    "offset": "position",
    "location": "position",
    "xyz": "position",
}
_ACCEPTED_PLACEMENTS = (
    "expected a build123d Location such as Pos(x, y, z), a "
    "{'position': [x, y, z], 'orientation': [rx, ry, rz]} mapping, or an [x, y, z] list or tuple"
)


def _check_placement_keys(placement: dict[Any, Any], name: str) -> None:
    """Raise ``ValueError`` for an unknown key or a missing ``position`` (ADR 0081)."""

    takes = "a placement mapping takes 'position' (required) and 'orientation'"
    for key in placement:
        if key in _PLACEMENT_KEYS:
            continue
        suggestion = _PLACEMENT_KEY_SYNONYMS.get(key) if isinstance(key, str) else None
        if suggestion is None and isinstance(key, str):
            close = difflib.get_close_matches(key, _PLACEMENT_KEYS, n=1, cutoff=0.8)
            suggestion = close[0] if close else None
        hint = f" (did you mean {suggestion!r}?)" if suggestion else ""
        raise ValueError(f"{name} {placement!r} has unknown key {key!r}{hint}; {takes}")
    if "position" not in placement:
        raise ValueError(f"{name} {placement!r} has no 'position'; {takes}")



def placement_position(placement: Any, name: str = "placement") -> list[float] | None:
    """Extract a ``[x, y, z]`` translation (mm) from a Location or plain mapping.

    Accepts a build123d ``Location`` (``placement.position``), a
    ``{"position": [...], "orientation": [...]}`` mapping (``orientation``
    optional), or a bare list or tuple, so that kernel-free synthetic
    publications can be placed in tests without build123d. Returns ``None``
    only for ``None`` (no placement).

    Raises ``ValueError`` starting with ``name`` (for example
    ``"object 'arm' placement"``) when the position, or a list or tuple
    placement of any length, is not three finite numbers (ADR 0072); when a
    mapping has a key other than ``position`` and ``orientation`` or lacks
    ``position``; and for any other value (ADR 0081).
    """

    if placement is None:
        return None
    position = getattr(placement, "position", None)
    if position is not None:
        return require_vector3(position, f"{name} position")
    if isinstance(placement, dict):
        _check_placement_keys(placement, name)
        return require_vector3(placement["position"], f"{name} position")
    if isinstance(placement, (list, tuple)):
        return require_vector3(placement, name)
    raise ValueError(f"{name} {placement!r} is not a placement: {_ACCEPTED_PLACEMENTS}")



def placement_record(placement: Any, name: str = "placement") -> dict[str, list[float]] | None:
    """Build the JSON ``{"position", "orientation"}`` record for a placement.

    Raises ``ValueError`` as :func:`placement_position` does, and when a
    mapping's ``orientation`` is not three finite numbers.
    """

    position = placement_position(placement, name)
    if position is None:
        return None
    orientation = getattr(placement, "orientation", None)
    if orientation is not None:
        orientation = vector_from(orientation)
    elif isinstance(placement, dict):
        orientation = require_vector3(placement.get("orientation", [0.0, 0.0, 0.0]), f"{name} orientation")
    else:
        orientation = [0.0, 0.0, 0.0]
    return {"position": position, "orientation": orientation}



# ADR 0085: orientation components (degrees) at or below this are identity.
# It admits build123d's signed zeros and the residue of a composed identity;
# 1e-9 degrees moves a point 1 m from the origin by under 2e-8 mm.
_ROTATION_TOLERANCE_DEG = 1e-9


def translation_only(placement: Any, name: str = "placement") -> list[float] | None:
    """Return the ``[x, y, z]`` position (mm) of a placement that has no rotation.

    Dict geometry and synthetic mates apply a placement as a translation
    only, so a rotation would be recorded and not applied (ADR 0085).
    Returns ``None`` for ``None``. Raises ``ValueError`` as
    :func:`placement_record` does, and, starting with ``"<name> orientation"``,
    when any orientation component exceeds 1e-9 degrees.
    """

    record = placement_record(placement, name)
    if record is None:
        return None
    orientation = record["orientation"]
    if any(abs(component) > _ROTATION_TOLERANCE_DEG for component in orientation):
        raise ValueError(
            f"{name} orientation {orientation!r} cannot be applied: dict geometry is translated only "
            "(ADR 0085); give the bbox already rotated with a position-only placement, "
            "or publish a build123d shape"
        )
    return record["position"]



def _location_from(value: Any, name: str = "mate frame") -> Any:
    """Coerce a mate frame (Location, 3-sequence, or mapping) to a Location.

    A ``{"position", "orientation"}`` mapping is the ``Location`` with the
    same numbers (mm, Euler degrees), so the rotation it states is the one
    applied and recorded (ADR 0088); a 3-sequence is a position. ``name``
    starts the ``ValueError`` for a malformed frame. ``value`` is never
    ``None``: ``_mate_frames`` rejects a ``None`` frame and every caller
    skips a ``None`` parent placement.
    """

    from build123d import Location

    if isinstance(value, Location):
        return value
    record = placement_record(value, name)
    assert record is not None  # value is not None (see docstring)
    rx, ry, rz = record["orientation"]
    if rx != 0.0 or ry != 0.0 or rz != 0.0:
        return Location(tuple(record["position"]), (rx, ry, rz))
    # No rotation: the position-only Location this function always built.
    return Location(tuple(record["position"]))



def _mate_frames(entry: dict[str, Any], parent: dict[str, Any]) -> tuple[Any, Any]:
    """Return the raw (anchor, target) frames a mate spec designates.

    The joint spelling reads ``RigidJoint.relative_location`` off both shapes;
    a missing joint name raises so the caller degrades it to a ``mate_failed``
    warning naming the part and joint. A ``None`` anchor or target raises the
    same way: ``mate()`` forbids it, but ``publish(mate=...)`` also takes a
    hand-built spec mapping. This is the only ``None`` check on the frames;
    both resolution functions call this first.
    """

    spec = entry["mate"]
    if spec.get("joint") is not None:
        joints = getattr(entry["object"], "joints", None) or {}
        parent_joints = getattr(parent["object"], "joints", None) or {}
        joint_name = spec["joint"]
        target_name = spec.get("target_joint") or joint_name
        if joint_name not in joints:
            raise ValueError(f"no joint {joint_name!r} on {entry['label']!r}")
        if target_name not in parent_joints:
            raise ValueError(f"no joint {target_name!r} on {parent['label']!r}")
        return joints[joint_name].relative_location, parent_joints[target_name].relative_location
    for frame in ("anchor", "target"):
        if spec[frame] is None:
            raise ValueError(
                f"{_frame_names(entry, parent)[frame]} is None: cannot interpret None as a mate frame; "
                "build the spec with mate(...)"
            )
    return spec["anchor"], spec["target"]



def _mate_pose(spec: dict[str, Any]) -> tuple[str, float, float]:
    """Return ``(kind, angle, travel)`` for a mate spec, defaulting to rigid."""

    kind = spec.get("kind", "rigid")
    angle = float(spec.get("angle", 0.0) or 0.0)
    travel = float(spec.get("travel", 0.0) or 0.0)
    return kind, angle, travel



def _frame_names(entry: dict[str, Any], parent: dict[str, Any]) -> dict[str, str]:
    """Field names for a mate's frames in validation errors (ADR 0072)."""

    label = entry["label"]
    return {
        "anchor": f"mate of {label!r} anchor",
        "target": f"mate of {label!r} target",
        "parent": f"mate of {label!r} parent {parent['label']!r} placement",
    }



def _mate_placement(entry: dict[str, Any], parent: dict[str, Any]) -> Any:
    """Compute the placement a mate resolves to: ``parent * target * J * anchor⁻¹``.

    ``J`` is the ADR 0025 pose about the target frame's local Z —
    ``Location((0, 0, travel), (0, 0, angle))`` — and the identity for rigid
    mates, reducing exactly to ADR 0024. Synthetic dict publications use plain
    position arithmetic so the mate machinery stays testable without a CAD
    kernel: their frames carry no orientation, so prismatic travel is a Z
    offset while revolute/cylindrical (a rotation of a bare bbox has no
    defined meaning) raise into the ``mate_failed`` degradation path. Real
    shapes compose build123d Locations, which the ADR 0024/0025 kernel probes
    verified against ``RigidJoint.connect_to`` and hand-checked hinge poses.
    """

    anchor, target = _mate_frames(entry, parent)
    kind, angle, travel = _mate_pose(entry["mate"])
    names = _frame_names(entry, parent)
    if isinstance(entry["object"], dict):
        if kind in ("revolute", "cylindrical"):
            raise ValueError(
                f"{kind!r} mate requires real geometry; synthetic publications "
                "support rigid and prismatic mates only"
            )
        # ADR 0085: the position arithmetic below is exact only when no frame
        # (the parent's placement included) carries a rotation.
        anchor_position = translation_only(anchor, names["anchor"])
        target_position = translation_only(target, names["target"])
        # _mate_frames rejected a None frame, so neither position is None.
        assert anchor_position is not None and target_position is not None
        parent_position = translation_only(parent.get("placement"), names["parent"]) or [0.0, 0.0, 0.0]
        pose_offset = [0.0, 0.0, travel]
        return [
            parent_value + target_value - anchor_value + pose_value
            for parent_value, target_value, anchor_value, pose_value in zip(
                parent_position, target_position, anchor_position, pose_offset, strict=True
            )
        ]
    placement = _location_from(target, names["target"])
    if kind != "rigid":
        from build123d import Location

        placement = placement * Location((0.0, 0.0, travel), (0.0, 0.0, angle))
    placement = placement * _location_from(anchor, names["anchor"]).inverse()
    parent_placement = parent.get("placement")
    if parent_placement is None:
        return placement
    return _location_from(parent_placement, names["parent"]) * placement



def _world_axis(world_target: Any) -> list[float]:
    """Return the unit joint axis in world coordinates for a real target frame.

    ADR 0025 fixes the joint axis as the *target frame's local Z*. Expressed in
    the world/assembly frame it is the image of the local unit-Z point under the
    world target frame ``world_target = parent_placement * target`` minus that
    frame's origin — pure Location algebra, identical to what ``_mate_placement``
    composes, so the axis is guaranteed consistent with the posed placement.
    """

    from build123d import Location

    tip = (world_target * Location((0.0, 0.0, 1.0))).position
    origin = world_target.position
    direction = [float(tip.X) - float(origin.X), float(tip.Y) - float(origin.Y), float(tip.Z) - float(origin.Z)]
    length = (direction[0] ** 2 + direction[1] ** 2 + direction[2] ** 2) ** 0.5
    if length == 0:
        return [0.0, 0.0, 0.0]
    return [component / length for component in direction]



# Mate kinds that carry a joint axis (a moving degree of freedom). ``rigid`` is
# a URDF *fixed* joint and has no axis, so no ``axis`` key is exported for it.
_KINEMATIC_KINDS = frozenset({"revolute", "prismatic", "cylindrical"})



def _mate_frame_export(entry: dict[str, Any], parent: dict[str, Any]) -> dict[str, Any]:
    """Serialize the frames that define a resolved mate (ADR 0038, D-013).

    Returns a JSON-safe record with the defining ``anchor`` and ``target``
    frames, the zero-pose ``origin`` (the child's placement at joint value 0),
    and — for kinematic kinds — the joint ``axis`` as a world-frame unit vector.
    Together with the parent's own placement (always recorded under D-014) these
    let a downstream consumer reconstruct the posed placement at any joint value
    as ``parent * target * J(pose) * anchor⁻¹`` without the design source.

    Computed here in ``resolve_mates`` because this is the one place that holds
    both the child entry and its parent entry — the parent is required to read a
    ``RigidJoint``-spelled ``target`` off the parent shape (via ``_mate_frames``).
    Real shapes compose build123d Locations; synthetic dict publications use the
    same translation-only arithmetic as ``_mate_placement``.
    """

    anchor, target = _mate_frames(entry, parent)
    kind, angle, travel = _mate_pose(entry["mate"])
    names = _frame_names(entry, parent)
    export: dict[str, Any] = {
        "anchor": placement_record(anchor, names["anchor"]),
        "target": placement_record(target, names["target"]),
    }

    if isinstance(entry["object"], dict):
        # Synthetic (kernel-free) path: frames are translation-only 3-sequences,
        # so the world axis is the frame's untransformed local Z and the
        # zero-pose origin is ``parent + target − anchor`` (travel excluded).
        anchor_position = placement_position(anchor, names["anchor"]) or [0.0, 0.0, 0.0]
        target_position = placement_position(target, names["target"]) or [0.0, 0.0, 0.0]
        parent_position = placement_position(parent.get("placement"), names["parent"]) or [0.0, 0.0, 0.0]
        origin_position = [
            parent_value + target_value - anchor_value
            for parent_value, target_value, anchor_value in zip(parent_position, target_position, anchor_position, strict=True)
        ]
        export["origin"] = {"position": origin_position, "orientation": [0.0, 0.0, 0.0]}
        # ADR 0048 (D-018): parent-relative origin. The parent placement is a
        # pure translation here, so ``parent⁻¹ · origin_world`` is just
        # ``origin_world − parent_position`` (which equals ``target − anchor``).
        origin_in_parent = [
            origin_value - parent_value for origin_value, parent_value in zip(origin_position, parent_position, strict=True)
        ]
        export["origin_in_parent"] = {"position": origin_in_parent, "orientation": [0.0, 0.0, 0.0]}
        if kind in _KINEMATIC_KINDS:
            export["axis"] = [0.0, 0.0, 1.0]
            # No parent rotation to remove -> parent-relative axis == world axis.
            export["axis_in_parent"] = [0.0, 0.0, 1.0]
            # ADR 0054 (D-034): the world joint frame (a point ON the axis + the
            # world direction), at joint value 0 and at the posed value. The
            # world target origin (parent + target here, translation-only) is a
            # point on the axis; the pose adds ``travel`` along +Z. Synthetic
            # mates are rigid/prismatic only, so there is no rotation to apply.
            joint_origin_zero = [
                parent_value + target_value
                for parent_value, target_value in zip(parent_position, target_position, strict=True)
            ]
            export["joint_world_zero"] = {"origin": joint_origin_zero, "axis": [0.0, 0.0, 1.0]}
            export["joint_world"] = {
                "origin": [joint_origin_zero[0], joint_origin_zero[1], joint_origin_zero[2] + travel],
                "axis": [0.0, 0.0, 1.0],
            }
        return export

    parent_placement = parent.get("placement")
    world_target = _location_from(target, names["target"])
    if parent_placement is not None:
        world_target = _location_from(parent_placement, names["parent"]) * world_target
    # Zero-pose origin: ``parent * target * anchor⁻¹`` — exactly what
    # ``_mate_placement`` computes when the pose ``J`` is the identity (angle 0,
    # travel 0), verified against its composition.
    origin_location = world_target * _location_from(anchor, names["anchor"]).inverse()
    export["origin"] = placement_record(origin_location)
    # ADR 0048 (D-018): parent-relative zero-pose origin for URDF ``<origin>``.
    # ``parent_placement⁻¹ · origin_world`` re-expresses the world origin in the
    # parent link frame; the round trip ``parent · origin_in_parent`` is exact.
    # A root parent's identity placement composes as a no-op, so parent-relative
    # equals world there (pinned by test).
    parent_rotation = placement_rotation(parent_placement)
    if parent_placement is not None:
        origin_in_parent = _location_from(parent_placement, names["parent"]).inverse() * origin_location
    else:
        origin_in_parent = origin_location
    export["origin_in_parent"] = placement_record(origin_in_parent)
    if kind in _KINEMATIC_KINDS:
        world_axis = _world_axis(world_target)
        export["axis"] = world_axis
        # ADR 0048 (D-018): parent-relative axis for URDF ``<axis>``. An axis is a
        # DIRECTION, so only the parent's rotation is inverted (``R_parentᵀ · v``);
        # the parent translation must never shift the vector.
        export["axis_in_parent"] = _apply_inverse_rotation(parent_rotation, world_axis)
        # ADR 0054 (D-034): the resolved world joint frame — a world POINT on the
        # joint axis plus the world axis DIRECTION — at joint value 0 and at the
        # posed value. The joint axis is the target frame's local Z (ADR 0025), so
        # ``world_target``'s origin is a canonical point on the axis (distinct from
        # the child link ``origin`` above, which is ``world_target * anchor⁻¹``).
        # The pose ``J = Location((0, 0, travel), (0, 0, angle))`` slides/rotates
        # about that axis: for a revolute the origin and axis are invariant, for a
        # prismatic the origin moves ``travel`` along the axis. Points get the full
        # transform; the axis is rotation-only, which ``_world_axis`` enforces.
        from build123d import Location

        export["joint_world_zero"] = {
            "origin": placement_position(world_target),
            "axis": world_axis,
        }
        world_posed = world_target * Location((0.0, 0.0, travel), (0.0, 0.0, angle))
        export["joint_world"] = {
            "origin": placement_position(world_posed),
            "axis": _world_axis(world_posed),
        }
    return export



def _pose_range_warnings(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Warn when a resolved pose sits outside its declared joint limits.

    The part is still placed at the requested pose — the geometry stays honest
    to what was asked and downstream checks see the offending configuration —
    so the warning is the machine-visible record of the limit violation.
    """

    spec = entry["mate"]
    warnings: list[dict[str, Any]] = []
    for pose_key, range_key in (("angle", "angle_range"), ("travel", "travel_range")):
        declared = spec.get(range_key)
        if declared is None:
            continue
        value = float(spec.get(pose_key, 0.0) or 0.0)
        low, high = float(declared[0]), float(declared[1])
        if not low <= value <= high:
            warnings.append(
                {
                    "type": "mate_out_of_range",
                    "label": entry["label"],
                    "message": f"{pose_key} {value:g} outside declared {range_key} "
                    f"[{low:g}, {high:g}] on {entry['label']!r}",
                }
            )
    return warnings



def _own_placement_is_nonidentity(obj: Any, tolerance: float = 1e-9) -> bool:
    """Return True when a real shape carries its own non-identity transform (ADR 0053, D-028).

    A part built as ``Pos(...) * shape`` (or moved/located) records that transform
    on the build123d object's ``.location``. A mate later poses the shape with
    ``obj.located(placement)``, which sets the location *absolutely* and discards
    whatever ``.location`` the shape held — so a non-identity own location is the
    exact thing a mate silently throws away (D-028).

    The check is total and never raises: any object without a readable
    ``.location`` (synthetic dicts, kernel-free stubs, anything unexpected)
    returns ``False``. "Non-identity" means any position or orientation component
    exceeds ``tolerance`` in absolute value — build123d spells the identity
    orientation as ``(-0.0, 0.0, -0.0)``, so absolute values make the comparison
    robust to signed zeros.
    """

    location = getattr(obj, "location", None)
    if location is None:
        return False
    position = getattr(location, "position", None)
    orientation = getattr(location, "orientation", None)
    if position is None:
        return False
    components: list[float] = []
    try:
        components.extend(float(component) for component in tuple(position))
        if orientation is not None:
            components.extend(float(component) for component in tuple(orientation))
    except (TypeError, ValueError):
        return False
    return any(abs(component) > tolerance for component in components)



def resolve_mates(published: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Resolve declarative mates into ordinary placements (ADR 0024).

    Iterates to a fixpoint so chains resolve regardless of publish order. All
    failure modes degrade to warnings rather than run failures: an unknown
    target label, a parent that itself could not be placed, a frame/joint the
    resolver cannot read, and mate cycles (whatever is left when no progress
    is possible) each leave that part unplaced with a descriptive record.
    """

    index = {entry["label"]: entry for entry in published}
    pending = {entry["label"]: entry for entry in published if entry.get("mate")}
    unplaced: set[str] = set()
    warnings: list[dict[str, Any]] = []
    progressed = True
    while pending and progressed:
        progressed = False
        for label in list(pending):
            entry = pending[label]
            to = entry["mate"].get("to")
            parent = index.get(to)
            if parent is None:
                warnings.append(
                    {
                        "type": "mate_unresolved",
                        "label": label,
                        "message": f"no published object {to!r} to mate {label!r} to",
                    }
                )
                unplaced.add(label)
                del pending[label]
                progressed = True
                continue
            if to in pending:
                continue  # the parent's own mate must resolve first
            if to in unplaced:
                warnings.append(
                    {
                        "type": "mate_unresolved",
                        "label": label,
                        "message": f"mate target {to!r} is itself unplaced; {label!r} left unplaced",
                    }
                )
                unplaced.add(label)
                del pending[label]
                progressed = True
                continue
            try:
                # Resolve placement and its defining-frame export together, then
                # assign atomically: a failure in either leaves the part unplaced
                # with a warning rather than half-placed (ADR 0038 D-013).
                placement = _mate_placement(entry, parent)
                frame_export = _mate_frame_export(entry, parent)
                # ADR 0053 (D-028): a mate poses the shape with located(placement),
                # which discards any transform baked into the shape's own
                # .location. Warn — but do not change the pose — when that is
                # about to silently drop an own placement (e.g. Pos(...)*shape).
                if _own_placement_is_nonidentity(entry["object"]):
                    warnings.append(
                        {
                            "type": "placement_overridden_by_mate",
                            "label": label,
                            "message": f"{label!r} carries its own placement "
                            f"(Pos/move/located) which the mate on {to!r} discards; "
                            "the part is posed by the mate only",
                        }
                    )
                entry["placement"] = placement
                entry["mate_export"] = frame_export
                warnings.extend(_pose_range_warnings(entry))
            except Exception as exc:
                warnings.append({"type": "mate_failed", "label": label, "message": str(exc)})
                unplaced.add(label)
            del pending[label]
            progressed = True
    cycle_labels = sorted(pending)
    for label in cycle_labels:
        warnings.append(
            {
                "type": "mate_unresolved",
                "label": label,
                "message": f"mate cycle involving {cycle_labels}; {label!r} left unplaced",
            }
        )
    return warnings
