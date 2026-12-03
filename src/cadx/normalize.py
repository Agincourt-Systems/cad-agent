"""Convert registry publications into the JSON object records of a run.

The records land in ``diagnostics.json`` under ``published`` and feed
``spatial.json``. Split out of ``runner.py`` by ADR 0067.
"""

from __future__ import annotations

from typing import Any

from cadx.mass import mass_properties
from cadx.placement import placed_object, placement_record, translation_only
from cadx.shared import require_vector3, vector_from


def _normalize_bbox(raw: Any, name: str) -> dict[str, list[float]]:
    """Normalize several likely build123d bounding-box representations.

    A mapping is a synthetic publication's bbox: its ``min`` and ``max``, when
    present, must be three finite numbers, or ``ValueError`` names the field
    as ``"<name>.min"`` (ADR 0072). Valid values are kept as given.
    """

    if isinstance(raw, dict):
        bbox = dict(raw)
        for corner in ("min", "max"):
            if corner in bbox:
                require_vector3(bbox[corner], f"{name}.{corner}")
    else:
        min_value = getattr(raw, "min", None)
        max_value = getattr(raw, "max", None)
        if callable(min_value):
            min_value = min_value()
        if callable(max_value):
            max_value = max_value()
        bbox = {"min": vector_from(min_value), "max": vector_from(max_value)}

    if "size" not in bbox and "min" in bbox and "max" in bbox:
        bbox["size"] = [max_v - min_v for min_v, max_v in zip(bbox["min"], bbox["max"], strict=True)]
    return bbox



def _shape_method(obj: Any, name: str) -> Any:
    """Call a build123d-style method if present; otherwise return ``None``."""

    method = getattr(obj, name, None)
    if method is None:
        return None
    return method() if callable(method) else method



def _count_selector(obj: Any, name: str) -> int | None:
    """Count topology selectors such as ``faces()`` when the object supports them."""

    selected = _shape_method(obj, name)
    if selected is None:
        return None
    try:
        return len(selected)
    except TypeError:
        return None



def _translate_bbox(bbox: dict[str, list[float]], position: list[float], name: str) -> dict[str, list[float]]:
    """Shift a synthetic bounding box by a placement translation (mm).

    ``position`` is a validated 3-vector. ``bbox.min`` and ``bbox.max`` are
    validated here, so a short corner raises ``ValueError`` naming
    ``"<name>.min"`` instead of losing a coordinate (ADR 0072).
    """

    shifted = dict(bbox)
    if "min" in bbox and "max" in bbox:
        require_vector3(bbox["min"], f"{name}.min")
        require_vector3(bbox["max"], f"{name}.max")
        shifted["min"] = [value + offset for value, offset in zip(bbox["min"], position, strict=True)]
        shifted["max"] = [value + offset for value, offset in zip(bbox["max"], position, strict=True)]
        shifted["size"] = [high - low for low, high in zip(shifted["min"], shifted["max"], strict=True)]
    return shifted



def _translate_center_of_mass(mass_properties: Any, position: list[float], name: str) -> Any:
    """Shift a synthetic publication's center of mass by a placement translation (mm).

    Returns a copy of ``mass_properties`` with ``center_of_mass`` moved by the
    validated 3-vector ``position`` (ADR 0087). A value that is not a mapping,
    or has no center of mass (absent or ``None``), is returned as given. A
    center of mass that is not three finite numbers raises ``ValueError``
    starting with ``name``. ``matrix_of_inertia`` is about the part centroid
    (ADR 0037), so a translation leaves it as written.
    """

    if not isinstance(mass_properties, dict) or mass_properties.get("center_of_mass") is None:
        return mass_properties
    center = require_vector3(mass_properties["center_of_mass"], name)
    moved = [value + offset for value, offset in zip(center, position, strict=True)]
    return {**mass_properties, "center_of_mass": moved}



def normalize_published(entry: dict[str, Any]) -> dict[str, Any]:
    """Convert a registry publication to JSON-safe spatial facts.

    A dict publication with a placement has its ``bbox`` and its
    ``mass_properties.center_of_mass`` translated by the placement position
    (ADRs 0014, 0087); its other keys are copied as written. Raises
    ``ValueError`` naming the part and field for a malformed placement,
    synthetic bbox corner, or center of mass to be moved (ADR 0072).
    """

    label = entry["label"]
    obj = entry["object"]
    placement = entry.get("placement")
    # ADR 0072: a malformed placement or synthetic bbox raises ValueError
    # starting with these names, which fails the run in the worker.
    bbox_name = f"object {label!r} bbox"
    placement_name = f"object {label!r} placement"
    if isinstance(obj, dict):
        normalized = dict(obj)
        # ADR 0049 (D-025): capture the part-frame bbox BEFORE the placement
        # translation shifts the world bbox into the assembly frame. A synthetic
        # publication's authored bbox is already at identity, so it is the
        # part-frame box verbatim.
        if "bbox" in normalized:
            normalized["bbox_local"] = _normalize_bbox(obj["bbox"], bbox_name)
        # ADR 0085: only the translation is applied, so a rotation fails.
        position = translation_only(placement, placement_name)
        if position is not None and "bbox" in normalized:
            normalized["bbox"] = _translate_bbox(normalized["bbox"], position, bbox_name)
        if position is not None and "mass_properties" in normalized:
            normalized["mass_properties"] = _translate_center_of_mass(
                normalized["mass_properties"], position, f"object {label!r} mass_properties.center_of_mass"
            )
    else:
        placed = placed_object(entry)
        bbox_method = getattr(placed, "bounding_box", None)
        bbox = _normalize_bbox(bbox_method() if callable(bbox_method) else getattr(placed, "bbox", {}), bbox_name)
        # ADR 0049 (D-025): the part-frame bbox is the bounding box of the
        # UNPLACED authored geometry (identity placement). This is measured
        # directly rather than by un-rotating the world AABB, which is not
        # invertible once the orientation has been collapsed into an
        # axis-aligned box. Rotation baked into the authored solid stays here;
        # only the placement (mate/``placement=``) transform is removed.
        local = entry["object"]
        local_bbox_method = getattr(local, "bounding_box", None)
        bbox_local = _normalize_bbox(
            local_bbox_method() if callable(local_bbox_method) else getattr(local, "bbox", {}), bbox_name
        )
        normalized = {
            "bbox": bbox,
            "bbox_local": bbox_local,
            "mass_properties": mass_properties(placed, placement),
            "topology": {
                "solids": _count_selector(placed, "solids"),
                "faces": _count_selector(placed, "faces"),
                "edges": _count_selector(placed, "edges"),
                "vertices": _count_selector(placed, "vertices"),
            },
        }

    normalized["id"] = f"obj.{label}"
    normalized["label"] = label
    normalized["role"] = entry.get("role", "part")
    if entry.get("metadata"):
        normalized["metadata"] = entry["metadata"]
    if "bbox" in normalized:
        normalized["bbox"] = _normalize_bbox(normalized["bbox"], bbox_name)
    if "bbox_local" in normalized:
        normalized["bbox_local"] = _normalize_bbox(normalized["bbox_local"], bbox_name)
    recorded_placement = placement_record(placement, placement_name)
    if recorded_placement is not None:
        normalized["placement"] = recorded_placement
    elif not entry.get("mate"):
        # ADR 0038 (D-014): a root/unmated part with no placement sits at the
        # assembly origin — record an explicit identity so consumers need no
        # missing-key/identity special-casing. A part that DOES declare a mate
        # but has no resolved placement is genuinely unplaced (unknown target,
        # cycle, failed frame): its placement key stays absent so the
        # warning-plus-absence signal from ADR 0024/0025 still flags it, rather
        # than silently seating it at identity.
        normalized["placement"] = {"position": [0.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0]}
    # Record the declared relationship (JSON-safe fields only) alongside the
    # resolved transform, so agents see why the part sits where it does. The
    # ADR 0025 pose fields ride along; rigid mates carry none of them.
    if entry.get("mate"):
        spec = entry["mate"]
        mate_record = {
            key: spec[key]
            for key in ("to", "joint", "target_joint", "kind", "angle", "travel", "angle_range", "travel_range")
            if spec.get(key) is not None
        }
        # ADR 0038 (D-013): serialize the defining frames (anchor/target), the
        # derived joint axis, and the zero-pose origin computed at resolution
        # time. Present only for mates that resolved successfully; an unresolved
        # mate carries the intent fields above but no frame export.
        if entry.get("mate_export"):
            mate_record.update(entry["mate_export"])
        normalized["mate"] = mate_record
    return normalized
