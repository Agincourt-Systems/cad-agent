"""In-process registry used while executing a design file.

``build123d`` objects are often difficult to rediscover automatically after a
script has finished because feature intent is encoded in Python control flow.
The registry gives design code an explicit, low-friction way to name final
objects and critical features.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


_PUBLISHED: list[dict[str, Any]] = []
_FEATURES: list[dict[str, Any]] = []
_FLATS: list[dict[str, Any]] = []
_PART_META: list[dict[str, Any]] = []
# Run-level assembly aggregation options (ADR 0046). Assembly-scoped rather than
# per-part, so it lives here as one dict rather than on any published entry.
_ASSEMBLY_OPTIONS: dict[str, Any] = {}


def clear_registry() -> None:
    """Reset the registry before each design execution."""

    _PUBLISHED.clear()
    _FEATURES.clear()
    _FLATS.clear()
    _PART_META.clear()
    _ASSEMBLY_OPTIONS.clear()


def assembly_options(*, include_roles: list[str] | None = None) -> None:
    """Declare run-level options for the assembly mass/CoM/inertia aggregate (ADR 0046).

    ``include_roles`` lists roles that are normally *non-physical* (``fixture``,
    ``reference``, ``datum``, ``keepout``) but should nonetheless be counted in
    the assembly aggregate for this run — e.g. a permanently-mounted counterweight
    modeled as a ``fixture``. Because the choice is a property of the whole
    assembly, not of one part, it is declared once here rather than per ``publish``.

    The option is assembly-scoped and persisted into ``diagnostics.json`` by the
    worker, so ``inspect_run`` reads it whether it runs right after the design or
    later via ``cadx inspect``. Calling again replaces the prior value; the roles
    are normalized to a plain list of strings so the record is JSON-safe.
    """

    _ASSEMBLY_OPTIONS.clear()
    if include_roles is not None:
        _ASSEMBLY_OPTIONS["include_roles"] = [str(role) for role in include_roles]


# Pose variables each mate kind accepts (ADR 0025). The joint axis is the
# mated frame's local Z: revolute rotates about it, prismatic slides along it,
# cylindrical does both. Ranges follow their pose variable.
_MATE_KIND_POSES: dict[str, tuple[str, ...]] = {
    "rigid": (),
    "revolute": ("angle",),
    "prismatic": ("travel",),
    "cylindrical": ("angle", "travel"),
}


# ADR 0061: a label becomes the export file name ``<label>.<ext>`` and the
# ``obj.<label>`` reference, which the evaluator splits on ".". The allowlist
# admits what is safe in both roles; a leading hyphen is excluded because a
# file named like a command-line option is a hazard for every later tool.
_LABEL_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_LABEL_MAX_LENGTH = 128


def _require_safe_label(label: Any) -> None:
    """Raise ``ValueError`` unless ``label`` is safe as a file name and reference."""

    if (
        not isinstance(label, str)
        or len(label) > _LABEL_MAX_LENGTH
        or _LABEL_PATTERN.fullmatch(label) is None
    ):
        raise ValueError(
            f"label {label!r} is invalid: a label must contain only ASCII letters, digits, "
            f"underscores, and hyphens, and must not start with a hyphen (at most {_LABEL_MAX_LENGTH} characters), "
            "because it is used as the export file name <label>.<ext> and in obj.<label> references"
        )


def _require_unused_label(label: str) -> None:
    """Reject a second publication under a label that is already published.

    A label is the part's identity everywhere downstream: every export is
    written to ``<label>.<ext>`` and every check resolves ``obj.<label>``
    through a label-keyed index. A repeated label therefore overwrites the
    first part's files and hides it from checks, with no warning. Raising here
    attributes the mistake to the design line that made it. ``publish`` and
    ``publish_sheet_metal`` share one namespace; ``publish_flat`` does not,
    because an explicit flat deliberately reuses its part's label.
    """

    if any(entry["label"] == label for entry in _PUBLISHED):
        raise ValueError(
            f"label {label!r} is already published; each published object needs a unique label"
        )


def mate(
    to: str,
    *,
    anchor: Any = None,
    target: Any = None,
    joint: str | None = None,
    target_joint: str | None = None,
    kind: str = "rigid",
    angle: float | None = None,
    travel: float | None = None,
    angle_range: Any = None,
    travel_range: Any = None,
) -> dict[str, Any]:
    """Declare a mate: this part's frame joins one on ``to``, posed by ``kind``.

    Two spellings of the frames (ADR 0024). Explicit: ``anchor`` is a build123d
    ``Location`` (or a bare 3-sequence, or a ``{"position", "orientation"}``
    mapping that means the ``Location`` with those numbers, ADR 0088) on this
    part and ``target`` one on the already-published part ``to``. Native joints: ``joint``/``target_joint``
    name ``RigidJoint``s on the two shapes whose ``relative_location``s become
    the frames (``target_joint`` defaults to ``joint``).

    ``kind`` selects the joint type (ADR 0025): ``"rigid"`` (default) locks the
    frames together; ``"revolute"`` rotates the child ``angle`` degrees about
    the target frame's Z axis; ``"prismatic"`` slides it ``travel`` mm along
    that axis; ``"cylindrical"`` does both. The placement resolves to
    ``parent * target * J(pose) * anchor⁻¹``. Optional ``angle_range`` /
    ``travel_range`` declare joint limits: an out-of-range pose is placed as
    requested and flagged with a ``mate_out_of_range`` warning. A pose argument
    foreign to the kind is an immediate ``ValueError`` so the authoring error
    is attributable to the design line that made it.
    """

    if kind not in _MATE_KIND_POSES:
        raise ValueError(f"unknown mate kind {kind!r}; expected one of {sorted(_MATE_KIND_POSES)}")
    allowed = _MATE_KIND_POSES[kind]
    for name, value in (("angle", angle), ("angle_range", angle_range)):
        if value is not None and "angle" not in allowed:
            raise ValueError(f"{name} does not apply to a {kind!r} mate")
    for name, value in (("travel", travel), ("travel_range", travel_range)):
        if value is not None and "travel" not in allowed:
            raise ValueError(f"{name} does not apply to a {kind!r} mate")

    if joint is None and (anchor is None or target is None):
        raise ValueError("mate() needs either joint=... or both anchor=... and target=...")
    if joint is not None and (anchor is not None or target is not None):
        raise ValueError("mate() takes either joint names or anchor/target frames, not both")

    spec: dict[str, Any]
    if joint is not None:
        spec = {"to": to, "joint": joint, "target_joint": target_joint or joint}
    else:
        spec = {"to": to, "anchor": anchor, "target": target}
    # Kinematic kinds always record their pose (defaulting to the zero pose)
    # so the spatial record states the posed value explicitly; rigid mates
    # carry no extra keys, keeping ADR 0024 records byte-identical.
    if kind != "rigid":
        spec["kind"] = kind
        if "angle" in allowed:
            spec["angle"] = float(angle) if angle is not None else 0.0
            if angle_range is not None:
                spec["angle_range"] = _pose_range(angle_range, "angle_range")
        if "travel" in allowed:
            spec["travel"] = float(travel) if travel is not None else 0.0
            if travel_range is not None:
                spec["travel_range"] = _pose_range(travel_range, "travel_range")
    return spec


def _pose_range(value: Any, name: str) -> list[float]:
    """Validate and normalize a declared (min, max) joint limit."""

    try:
        low, high = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError(f"{name} must be a (min, max) pair: {exc}") from exc
    if len(value) != 2 or low > high:
        raise ValueError(f"{name} must be a (min, max) pair with min <= max, got {value!r}")
    return [low, high]


# ADR 0055 (D-031): accepted density units and their factor to the canonical
# g/mm³ that every emitted mass / mass-inertia label assumes. 1 kg = 1000 g, so
# a kg/mm³ density scales by 1000 to become g/mm³.
_DENSITY_UNITS: dict[str, float] = {"g/mm^3": 1.0, "kg/mm^3": 1000.0}


def publish(
    label: str,
    obj: Any,
    role: str = "part",
    placement: Any = None,
    mate: Any = None,
    density_unit: str = "g/mm^3",
    **metadata: Any,
) -> None:
    """Publish a named object for inspection and export.

    ``obj`` may be a real build123d shape or a dictionary containing already
    normalized geometry facts. The dictionary form keeps unit tests independent
    from a full CAD kernel installation.

    ``label`` must be unique among published objects (including sheet-metal
    parts) and match ``[A-Za-z0-9_][A-Za-z0-9_-]*`` with at most 128 characters
    (ADR 0061); a repeated or unsafe label raises :class:`ValueError`.

    ``placement`` is an optional build123d ``Location`` that positions the part
    in a common assembly frame. When supplied, the harness applies it before
    computing bounding boxes, mass properties, and exports, so cross-part checks
    (hole alignment, interference) observe every part in one coordinate system.

    ``mate`` is the declarative alternative (ADR 0024): a :func:`mate` spec
    naming another published part and a pair of frames; the harness resolves it
    into a placement. The two are mutually exclusive because a part cannot have
    both a hand-computed transform and a derived one.

    **Density unit contract (ADR 0055, D-031).** An explicit ``density=`` keyword
    is in **g/mm³** — the unit every emitted mass (grams) and mass-inertia
    (``g*mm^2``) label assumes. If your density is in a different unit, declare it
    with ``density_unit=`` (``"g/mm^3"`` default, or ``"kg/mm^3"``): the harness
    normalizes the stored density to g/mm³ at publish time (kg/mm³ ``× 1000``) so
    every label stays correct, and records the author's declared unit as
    ``metadata.density_unit_declared``. An unknown ``density_unit`` string raises
    :class:`ValueError` here, at the design line. The material-implied density
    path (:mod:`cadx.density`) is unaffected — it always resolves to g/mm³.
    """

    if placement is not None and mate is not None:
        raise ValueError("publish() accepts either placement or mate, not both")
    _require_safe_label(label)
    _require_unused_label(label)

    # ADR 0055 (D-031): validate the unit first (a typo fails loudly even when no
    # density is supplied), then normalize an explicit density to g/mm³ so every
    # downstream label is universally true. The default unit scales by 1.0 and
    # records nothing, keeping density-free and g/mm³ runs byte-identical.
    if density_unit not in _DENSITY_UNITS:
        raise ValueError(
            f"unknown density_unit {density_unit!r}; expected one of {sorted(_DENSITY_UNITS)}"
        )
    factor = _DENSITY_UNITS[density_unit]
    if factor != 1.0 and isinstance(metadata.get("density"), (int, float)):
        metadata["density"] = float(metadata["density"]) * factor
        metadata["density_unit_declared"] = density_unit
    entry: dict[str, Any] = {
        "label": label,
        "role": role,
        "object": obj,
        "placement": placement,
        "metadata": metadata,
    }
    if mate is not None:
        entry["mate"] = dict(mate)
    _PUBLISHED.append(entry)


def publish_flat(label: str, profile: Any, *, layer: str = "cut", thickness_mm: float | None = None, **meta: Any) -> None:
    """Publish a 2D flat profile for DXF (laser/waterjet) export.

    ``profile`` is the flat cut outline plus any interior cutout wires, expressed
    as a build123d ``Sketch``, ``Face``, or planar ``Compound``. SendCutSend and
    similar shops consume 2D vector files (DXF) for flat parts, so this channel
    exists alongside the 3D ``publish`` channel: the worker writes one
    ``<label>.dxf`` per flat publication.

    The profile is stored by reference rather than deep-copied because it wraps
    an Open Cascade handle, exactly as ``publish`` keeps the live object. Extra
    keyword metadata is preserved for downstream BOM/DFM consumers. An unsafe
    ``label`` raises ``ValueError`` (ADR 0061).
    """

    _require_safe_label(label)
    _FLATS.append(
        {
            "label": label,
            "profile": profile,
            "layer": layer,
            "thickness_mm": thickness_mm,
            "metadata": meta,
        }
    )


def publish_sheet_metal(
    label: str,
    part: Any,
    *,
    layer: str = "cut",
    role: str = "part",
    placement: Any = None,
    mate: Any = None,
    **metadata: Any,
) -> None:
    """Publish a folded sheet-metal part: 3D solid + flat pattern + bend table.

    ``part`` is a :class:`cadx.sheetmetal.SheetMetalPart`. Its folded solid is
    stored as the published object so the existing STEP/STL/GLB exports and
    spatial checks see the assembled pose, while its flat pattern, bend lines, and
    bend table travel under an internal ``flat`` key that ``cadx.exports`` consumes
    to emit the combined cut+bend DXF and the ``bends.json`` bend table. The internal
    ``flat`` key also makes auto-flatten (ADR 0013) skip this entry, so the bend
    DXF is never overwritten by a naive flatten of the folded solid.

    ADR 0041 (deficiency D-020): ``placement`` and ``mate`` accept exactly what
    :func:`publish` accepts, and are recorded on the published entry so the
    mate resolution (``cadx.placement``) and record normalization (ADR 0038 semantics)
    treat a folded sheet part identically to a plain part — a clevis is a folded
    sheet part and must be a revolute-mate child through the public API. The two
    are mutually exclusive (a part cannot have both a hand-computed and a derived
    transform), mirroring :func:`publish`. Placement moves only the folded solid
    (its bounding box, mass properties, and 3-D exports); the flat DXF,
    ``bends.json``, and the bend/hole spatial features below stay in the
    **flat-pattern frame**, which is a press-brake / laser quantity independent of
    the assembled pose.

    ADR 0033 (deficiency D-004): each bend is ALSO published as a ``kind="bend"``
    spatial feature so the ``min_bend_radius`` / ``hole_to_bend`` DFM rules (which
    only inspect ``spatial.json`` features) finally bind on the real bend flow.
    Previously bends were recorded only in ``bends.json``, leaving those safety
    rules inert — a sub-minimum inside radius passed manufacturability silently.
    The feature's ``line`` (and its midpoint ``center``) are emitted in the
    flat-pattern frame, the same coordinates ``bends.json`` carries, so the press-
    brake table and the DFM feature share one definition of every bend line.
    """

    if placement is not None and mate is not None:
        raise ValueError("publish_sheet_metal() accepts either placement or mate, not both")
    _require_safe_label(label)
    _require_unused_label(label)

    # ADR 0050: serialize the flat blank's own description — developed length,
    # blank width, sheet thickness — as a ``sheet`` metadata block, so the DFM
    # rules (min_flange's blank_length, hole_to_edge's frame:flat extents, every
    # thickness-relative limit) read the facts from ``spatial.json`` instead of
    # requiring explicit check parameters. The folded solid's smallest bbox
    # dimension is NOT the thickness (on most folded parts it is the strip
    # width), so without this block the thickness fallback is silently wrong. A
    # caller-supplied ``sheet`` metadata key wins; a hand-built SheetMetalPart
    # without the ADR 0050 fields gets no block (both leave behavior exactly as
    # before this ADR).
    if "sheet" not in metadata:
        sheet: dict[str, Any] = {"blank_length": float(part.developed_length)}
        if getattr(part, "width", None) is not None:
            sheet["blank_width"] = float(part.width)
        if getattr(part, "thickness", None) is not None:
            sheet["thickness"] = float(part.thickness)
        if len(sheet) == 3:
            metadata["sheet"] = sheet

    entry: dict[str, Any] = {
        "label": label,
        "role": role,
        "object": part.folded,
        "placement": placement,
        "metadata": metadata,
        "flat": {
            "profile": part.flat_profile,
            "layer": layer,
            "bend_lines": part.bend_lines,
            "bends": part.bends,
            # ADR 0082: advisory records (unusual k-factor) for the run's
            # warnings; a hand-built part may lack the attribute.
            "warnings": list(getattr(part, "warnings", None) or []),
        },
    }
    if mate is not None:
        entry["mate"] = dict(mate)
    _PUBLISHED.append(entry)

    # Emit one kind="bend" spatial feature per bend so the bend DFM rules fire.
    # ``publish_feature`` namespaces the id as ``feat.<id>``; ``source_object``
    # binds each bend to this part's published object (``obj.<label>``) for
    # thickness resolution and hole-to-bend pairing. The ``line`` is the flat-
    # pattern bend line (as in ``bends.json``); ``center`` is its midpoint.
    for index, row in enumerate(part.bends):
        line = row["line"]
        center = [
            (line[0][0] + line[1][0]) / 2.0,
            (line[0][1] + line[1][1]) / 2.0,
            0.0,
        ]
        publish_feature(
            f"{label}_bend_{index}",
            "bend",
            inside_radius=row["inside_radius"],
            line=line,
            center=center,
            angle=row["angle"],
            direction=row["direction"],
            source_object=f"obj.{label}",
        )

    # ADR 0040 (deficiency D-019): each flat-pattern hole/cutout is republished as
    # a spatial feature in the flat-pattern frame so the ADR 0018 DFM rules bind on
    # API-placed holes (no hand-published redundant feature). A round hole uses
    # kind="cylindrical_hole" — the exact string the min_hole_diameter /
    # hole_to_edge / hole_to_bend rules key on — so those rules fire automatically;
    # a rectangular cutout is emitted as kind="cutout" for provenance. The holes
    # already live in the exported DXF (they are inner wires of the flat profile)
    # and in the folded solid (subtracted material); this only adds the DFM record.
    for index, hole in enumerate(getattr(part, "holes", None) or []):
        if hole["kind"] == "cylindrical_hole":
            publish_feature(
                f"{label}_hole_{index}",
                "cylindrical_hole",
                diameter=hole["diameter"],
                center=hole["center"],
                axis=[0.0, 0.0, 1.0],
                through=True,
                source_object=f"obj.{label}",
            )
        else:
            publish_feature(
                f"{label}_hole_{index}",
                "cutout",
                length=hole["length"],
                width=hole["width"],
                center=hole["center"],
                source_object=f"obj.{label}",
            )


# ADR 0057 (deficiency D-032): the closed set of keys a per-feature ``tolerance``
# dict may carry. ``fit`` is an ISO tolerance-class / fit designation passed
# through verbatim (no ISO 286 deviation table — a fit string is opaque to cadx);
# ``note`` is free text; ``nominal``/``tol_plus``/``tol_minus`` are millimetre
# sizes. The set is closed so a typo (``{"ft": "H7"}``) fails loudly at the
# publishing design line instead of vanishing into the feature record.
_TOLERANCE_STRING_KEYS = ("fit", "note")
_TOLERANCE_NUMERIC_KEYS = ("nominal", "tol_plus", "tol_minus")
_TOLERANCE_KEYS = frozenset(_TOLERANCE_STRING_KEYS + _TOLERANCE_NUMERIC_KEYS)


def _validate_tolerance(tolerance: Any) -> dict[str, Any]:
    """Validate a per-feature ``tolerance`` dict and return a normalized copy (ADR 0057).

    The dict is kept a plain, JSON-safe mapping that serializes as-is onto the
    feature record. Validation is deliberately light:

    * ``tolerance`` itself must be a mapping and must carry at least one key (an
      empty dict states no fit and is almost always a mistake).
    * Only the keys in :data:`_TOLERANCE_KEYS` are allowed; any other key raises a
      ``ValueError`` naming it, so a typo is attributable to the design line.
    * ``fit`` and ``note`` must be strings; ``fit`` is stored VERBATIM — cadx does
      not resolve a fit into deviations (out of scope, see ADR 0057).
    * ``nominal``/``tol_plus``/``tol_minus`` must be real numbers and are
      normalized to ``float`` for a stable record shape. Booleans are rejected:
      ``bool`` is an ``int`` subclass but is never a size.
    """

    if not isinstance(tolerance, dict):
        raise ValueError(f"tolerance must be a dict, got {type(tolerance).__name__}")
    if not tolerance:
        raise ValueError("tolerance dict is empty; supply at least one of " f"{sorted(_TOLERANCE_KEYS)}")
    unknown = set(tolerance) - _TOLERANCE_KEYS
    if unknown:
        raise ValueError(
            f"unknown tolerance key(s) {sorted(unknown)}; expected a subset of {sorted(_TOLERANCE_KEYS)}"
        )

    normalized: dict[str, Any] = {}
    for key, value in tolerance.items():
        if key in _TOLERANCE_STRING_KEYS:
            if not isinstance(value, str):
                raise ValueError(f"tolerance {key!r} must be a string, got {type(value).__name__}")
            normalized[key] = value
        else:  # numeric key
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"tolerance {key!r} must be a number, got {type(value).__name__}")
            normalized[key] = float(value)
    return normalized


def publish_feature(feature_id: str, kind: str, **properties: Any) -> None:
    """Publish a critical feature such as a hole, slot, boss, rib, or datum.

    ADR 0057 (deficiency D-032): pass an optional ``tolerance`` dict to attach a
    fit / deviation to the feature — e.g. ``tolerance={"fit": "H7",
    "nominal": 16.0}`` for a 16 H7 bearing seat or ``{"tol_plus": 0.02,
    "tol_minus": -0.01, "note": "press fit"}`` for discrete deviations. It is
    validated (see :func:`_validate_tolerance`) and stored verbatim on the
    feature record, so it rides the existing feature passthrough into
    ``spatial.json`` and is rolled up by ``cadx bom``. Features published without
    a ``tolerance`` are byte-identical to before.
    """

    # Validate the tolerance at publish time so a mistyped fit fails on the design
    # line that made it. Kept a plain dict so it serializes as-is downstream.
    if "tolerance" in properties:
        properties["tolerance"] = _validate_tolerance(properties["tolerance"])

    feature = {"id": f"feat.{feature_id}" if not feature_id.startswith("feat.") else feature_id, "kind": kind}
    feature.update(properties)
    _FEATURES.append(feature)


def publish_part_meta(
    label: str,
    *,
    vendor: str | None = None,
    material: str | None = None,
    thickness_mm: float | None = None,
    finish: str | None = None,
    qty: int = 1,
    source_url: str | None = None,
    unit_cost: float | None = None,
    part_number: str | None = None,
    process: str | None = None,
) -> None:
    """Declare purchasing/manufacturing metadata for a published part.

    The harness joins this with auto-derived geometry facts (flat-pattern area,
    bounding box, hole count) into a bill of materials via ``cadx bom``. All ten
    fields are stored explicitly — defaulting to ``None`` (or ``qty=1``) — so the
    diagnostics record shape is fixed regardless of which keywords the author
    supplied, which keeps the downstream BOM aggregation simple and total.
    """

    _PART_META.append(
        {
            "label": label,
            "vendor": vendor,
            "material": material,
            "thickness_mm": thickness_mm,
            "finish": finish,
            "qty": qty,
            "source_url": source_url,
            "unit_cost": unit_cost,
            "part_number": part_number,
            "process": process,
        }
    )


def snapshot_registry() -> dict[str, Any]:
    """Return a defensive copy of all publications captured this run."""

    # Published CAD objects may wrap Open Cascade handles that are expensive or
    # impossible to deepcopy. Preserve the object references for export and
    # normalization while copying the JSON-like metadata around them.
    published = []
    for entry in _PUBLISHED:
        snapshot_entry = {
            "label": entry["label"],
            "role": entry["role"],
            "object": entry["object"],
            # The Location is carried by reference like the object: it wraps an
            # Open Cascade transform that is not deepcopy-safe.
            "placement": entry.get("placement"),
            "metadata": deepcopy(entry["metadata"]),
        }
        # Sheet-metal publications attach a flat pattern + bend table whose
        # build123d shapes must also be carried by reference, not deepcopied.
        if entry.get("flat") is not None:
            snapshot_entry["flat"] = entry["flat"]
        # Mate specs may contain build123d Locations, carried by reference
        # like placements; cadx.placement resolves them into placements.
        if entry.get("mate") is not None:
            snapshot_entry["mate"] = entry["mate"]
        published.append(snapshot_entry)
    # Flat profiles keep their build123d object by reference (Open Cascade
    # handles are not deepcopy-safe) while their JSON-like metadata is copied.
    flats = [
        {
            "label": entry["label"],
            "profile": entry["profile"],
            "layer": entry["layer"],
            "thickness_mm": entry["thickness_mm"],
            "metadata": deepcopy(entry["metadata"]),
        }
        for entry in _FLATS
    ]
    return {
        "published": published,
        "features": deepcopy(_FEATURES),
        "flats": flats,
        "part_meta": deepcopy(_PART_META),
        # Run-level assembly options (ADR 0046); empty when the design declared none.
        "assembly_options": deepcopy(_ASSEMBLY_OPTIONS),
    }
