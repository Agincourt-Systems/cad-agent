"""Spatial inspection for run artifacts.

The first inspector consumes the normalized publications captured during
``cadx run``. Future versions can augment this with automatic build123d
topology detection, but explicit publications provide the stable feature IDs an
agent needs immediately.
"""

from __future__ import annotations

from functools import partial
from itertools import product
from math import atan2, cos, degrees, floor, pi, sin, sqrt
from pathlib import Path
from typing import Any, Callable

from cadx.files import read_json, write_json
from cadx.shared import resolve_export_path, vector_from


# Maximum size and position mismatch, in model units (mm), for an explicit
# publication and a detected feature to be treated as the same physical
# feature. Tight enough that two real features are never merged, loose enough
# to absorb STEP round-trip noise. Publications further off than this keep
# double-counting on purpose: that discrepancy is signal for the agent.
_DEDUP_TOLERANCE = 0.05

# Size properties compared during deduplication when both sides publish them,
# with the largest mismatch that still counts as the same feature. Lengths use
# _DEDUP_TOLERANCE (mm); a cone's included angle (ADR 0073) is in degrees, and
# 0.05 degrees keeps a published 82 degree countersink apart from a measured 90.
_DEDUP_SIZE_TOLERANCES = {
    "diameter": _DEDUP_TOLERANCE,
    "width": _DEDUP_TOLERANCE,
    "length": _DEDUP_TOLERANCE,
    "diameter_major": _DEDUP_TOLERANCE,
    "diameter_minor": _DEDUP_TOLERANCE,
    "included_angle_deg": 0.05,
}

# Kinds whose published "center" may legitimately sit anywhere along the
# feature axis, so matching measures radial distance to the detected axis
# line instead of point-to-point distance.
_AXIAL_KINDS = {"cylindrical_hole", "cylindrical_boss"}

# Full conical faces (ADR 0073). They match publications by axis line like
# cylinders, but carry no ``diameter``, so they stay out of the sheet-hole
# suppression and every rule that reads one.
_CONICAL_KINDS = {"conical_hole", "conical_boss"}

# A conical face is a full revolution when its angular parameter spans 2*pi
# within this many radians (ADR 0073).
_FULL_TURN_TOLERANCE = 1e-6

# A cone's narrow end meets a bore (``countersink_of``, ADR 0073) when the
# diameters and the end centres agree within this many mm: far above
# round-off on one BREP, far below any real step between two diameters.
_COUNTERSINK_TOLERANCE = 1e-3

# Radius tolerance (mm) for recognising a folded-solid re-detection of an
# authored sheet-metal hole (D-029, ADR 0051). A folded sheet blank's only
# full-cylinder faces are its authored bores, so a size match on the owning sheet
# part is a reliable duplicate signal without any cross-frame geometry. Kept in
# the same 0.05 mm band as _DEDUP_TOLERANCE so the two matchers agree on "same
# size" and neither ever merges two physically distinct features.
_SHEET_HOLE_RADIUS_TOLERANCE = 0.05

# Probes that decide whether a hole end is open (ADR 0066) sit this far (mm)
# beyond the end and inside the wall: far above STEP round-trip noise and the
# 1e-6 mm on-face classifier tolerance, far below any real wall or shoulder.
# Four probes around the ring find a shoulder that is not rotationally
# uniform; each open end costs one classifier call per probe.
_END_PROBE_OFFSET = 1e-3
_END_PROBE_COUNT = 4

# The face across a hole's end circle answers the probes without the
# classifier (:func:`_end_topology`) unless its tangent lies within this many
# degrees of the probe direction, where the faces' curvature over the probe's
# 1.4e-3 mm could put the probe on either side. A circle edge belongs to the
# end being tested when its centre and radius agree within this many mm.
_END_TOPOLOGY_MARGIN_DEG = 5.0
_END_EDGE_TOLERANCE = 1e-4

# Keys of a confirming detection that never move onto the explicit record
# (ADR 0066): identity, the ``detected`` provenance tag that
# ``exclude_detected`` filters on, and the owner, which is ambiguous when an
# unsourced publication matches coaxial holes on several stacked parts.
_MERGE_EXCLUDED_KEYS = {"id", "kind", "detected", "source_object"}

# Roles that are reference/keep-out geometry rather than physical parts, so they
# do not contribute to the assembly's aggregate mass. Every other role
# (including the idiomatic "part" and "final") is a physical part.
_NON_PHYSICAL_ROLES = {"fixture", "reference", "datum", "keepout"}


def _with_bbox_size(obj: dict[str, Any]) -> dict[str, Any]:
    """Ensure every object bbox includes a ``size`` vector."""

    bbox = obj.setdefault("bbox", {})
    if "size" not in bbox and "min" in bbox and "max" in bbox:
        # Reads a diagnostics.json of any age, so a malformed bbox is kept as it is
        # rather than failing the inspection (ADR 0072 classification).
        bbox["size"] = [max_v - min_v for min_v, max_v in zip(bbox["min"], bbox["max"], strict=False)]
    return obj


def _bbox_dict(raw: Any) -> dict[str, list[float]]:
    """Normalize a build123d bounding box object."""

    min_value = raw.min() if callable(getattr(raw, "min", None)) else raw.min
    max_value = raw.max() if callable(getattr(raw, "max", None)) else raw.max
    minimum = vector_from(min_value)
    maximum = vector_from(max_value)
    return {
        "min": minimum,
        "max": maximum,
        "size": [max_v - min_v for min_v, max_v in zip(minimum, maximum, strict=True)],
    }


def _step_exports(diagnostics: dict[str, Any], run_dir: Path) -> list[dict[str, Any]]:
    """Return STEP export records with paths usable from the current process.

    The combined assembly export (ADR 0023) is excluded: feature detection
    must run once per part, not a second time over the same geometry under a
    bogus ``obj.assembly`` source object.
    """

    return [
        {**export, "path": str(resolve_export_path(run_dir, export["path"]))}
        for export in diagnostics.get("exports", [])
        if export.get("format") == "step" and not export.get("assembly")
    ]


def _dominant_axis(direction: list[float]) -> int:
    """Return the index of the axis most aligned with a direction vector."""

    return max(range(3), key=lambda index: abs(direction[index]))


def _center_from_bbox(bbox: dict[str, list[float]]) -> list[float]:
    """Return a bounding-box center point."""

    return [
        (min_value + max_value) / 2
        for min_value, max_value in zip(bbox["min"], bbox["max"], strict=True)
    ]


def _is_close(left: float, right: float, tolerance: float = 1e-5) -> bool:
    """Small absolute comparison helper for topology-derived values."""

    return abs(left - right) <= tolerance


def _is_principal_axis(axis: list[float]) -> bool:
    """True when a direction lies along world X, Y, or Z (either sense)."""

    norm = sqrt(sum(component * component for component in axis))
    return norm > 0 and max(abs(component) for component in axis) >= norm * (1 - 1e-9)


def _is_full_cylindrical_face(face_bbox: dict[str, list[float]], radius: float, axis_index: int) -> bool:
    """Identify full cylindrical faces versus partial slot-end cylinders.

    ``face_bbox`` must be axis-aligned in a frame where the cylinder axis is the
    coordinate axis ``axis_index``: a full cylinder then spans exactly one
    diameter along both other axes, a partial one does not.
    """

    diameter = radius * 2
    perpendicular_axes = [axis for axis in range(3) if axis != axis_index]
    return all(_is_close(face_bbox["size"][axis], diameter, 1e-4) for axis in perpendicular_axes)


def _unit(vector: list[float]) -> list[float]:
    norm = sqrt(sum(component * component for component in vector))
    return [component / norm for component in vector]


def _dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _perpendicular_basis(unit: list[float]) -> tuple[list[float], list[float]]:
    """Two unit vectors perpendicular to ``unit`` and to each other."""

    helper = [0.0, 1.0, 0.0] if abs(unit[0]) > 0.9 else [1.0, 0.0, 0.0]
    first = _unit(
        [
            unit[1] * helper[2] - unit[2] * helper[1],
            unit[2] * helper[0] - unit[0] * helper[2],
            unit[0] * helper[1] - unit[1] * helper[0],
        ]
    )
    second = [
        unit[1] * first[2] - unit[2] * first[1],
        unit[2] * first[0] - unit[0] * first[2],
        unit[0] * first[1] - unit[1] * first[0],
    ]
    return first, second


def _is_convex(face: Any, axis: list[float], origin: list[float]) -> bool:
    """True when the material is inside a face of revolution (a boss), False
    when it surrounds the face (a hole). ADR 0066, ADR 0073.

    ``Face.normal_at`` honours the face orientation, so it is the solid's
    outward normal: it points away from the axis on a boss and toward the
    axis in a hole. ``origin`` is a point on the axis (mm).
    """

    point = vector_from(face.position_at(0.5, 0.5))
    normal = vector_from(face.normal_at(0.5, 0.5))
    unit = _unit(axis)
    offset = [p - o for p, o in zip(point, origin, strict=True)]
    along = _dot(offset, unit)
    radial = [component - along * u for component, u in zip(offset, unit, strict=True)]
    return _dot(normal, radial) > 0


class _MaterialTest:
    """Whether a point (mm) lies inside any solid of a shape.

    Uses one OCCT classifier per solid, reused for every point:
    ``Solid.is_inside`` builds a new classifier per call and is about ten
    times slower, which made a 100-hole plate take 17 s to inspect. A
    classifier is built on a solid's first use, since :func:`_end_topology`
    usually answers without one. A point outside a solid's bounding box
    skips that solid's classifier; through holes in a plate never reach it.
    A point on a face counts as inside, as in ``Solid.is_inside``.
    """

    def __init__(self, shape: Any) -> None:
        # [bounding box, solid, classifier or None until first used]
        self._solids: list[list[Any]] = [[_bbox_dict(solid.bounding_box()), solid, None] for solid in shape.solids()]

    def _boxed(self, point: list[float]) -> list[list[Any]]:
        return [
            entry
            for entry in self._solids
            if all(low - 1e-6 <= value <= high + 1e-6 for value, low, high in zip(point, entry[0]["min"], entry[0]["max"], strict=True))
        ]

    def may_be_inside(self, point: list[float]) -> bool:
        """False when the point lies outside every solid's bounding box."""

        return bool(self._boxed(point))

    def __call__(self, point: list[float]) -> bool:
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN

        for entry in self._boxed(point):
            if entry[2] is None:
                entry[2] = BRepClass3d_SolidClassifier(entry[1].wrapped)
            classifier = entry[2]
            classifier.Perform(gp_Pnt(*point), 1e-6)
            if classifier.State() == TopAbs_IN or classifier.IsOnAFace():
                return True
        return False


def _end_is_open(
    inside: _MaterialTest,
    center: list[float],
    axis: list[float],
    offset: float,
    radius: float,
    faces_decide: Callable[[], bool | None] | None = None,
    closes_inward: Callable[[], bool] | None = None,
) -> bool:
    """True when there is no material just beyond one end of a cylinder.

    ``center`` is the cylinder's mid-depth point on its axis (mm) and
    ``offset`` the signed axial distance from it to the end being tested.
    The probes sit just beyond the end on a ring just inside the wall, so an
    annular shoulder such as a counterbore floor closes the end, while a
    narrower bore continuing along the axis does not (ADR 0066).

    A probe outside every solid's bounding box is outside the material at no
    cost. For the others, ``faces_decide`` (a call of the
    :func:`_end_topology` test) gives the answer when it can; the classifier
    answers only when it returns ``None``.

    The probes see only the first 1e-3 mm beyond the end, where a ball end
    or a point sharper than 90 degrees has not yet left the wall by 1e-3 mm.
    An end they call open is therefore closed when ``closes_inward`` (a call
    of the :func:`_end_closure` test) finds the surface beyond it coming
    inside the circle.
    """

    unit = _unit(axis)
    distance = offset + (_END_PROBE_OFFSET if offset >= 0 else -_END_PROBE_OFFSET)
    base = [c + distance * u for c, u in zip(center, unit, strict=True)]
    first, second = _perpendicular_basis(unit)
    ring = radius - min(_END_PROBE_OFFSET, radius / 2)
    probes = [
        [b + ring * (cos(angle) * f + sin(angle) * s) for b, f, s in zip(base, first, second, strict=True)]
        for angle in (2 * pi * step / _END_PROBE_COUNT for step in range(_END_PROBE_COUNT))
    ]
    probes = [point for point in probes if inside.may_be_inside(point)]
    if not probes:
        return True
    decided = None if faces_decide is None else faces_decide()
    is_open = decided if decided is not None else not any(inside(point) for point in probes)
    return is_open and not (closes_inward is not None and closes_inward())


def _end_topology(shape: Any) -> Callable[[Any, list[float], list[float], float, float], bool | None] | None:
    """Return a test that answers :func:`_end_is_open` from the faces that
    meet a cylinder's end circle, or ``None`` when ``shape`` is not one solid.

    The probes of :func:`_end_is_open` each cost a solid-classifier call that
    grows with the part's face count, so a plate of 100 counterbored holes
    took more than ten times as long to inspect as one of plain holes,
    whose probes fall outside the plate's bounding box. The answer is
    already fixed by the face F across the end circle: a probe sits 1e-3 mm
    beyond the end and 1e-3 mm inside the wall, in the direction at
    ``probe_deg`` (135 degrees) from the outward radial direction, measured
    in the plane of the axis and the radius. Around the edge, material runs
    from the cylinder wall, at -90 degrees, to F's tangent direction away
    from the edge, at ``theta``; F's outward normal turned by -90 degrees
    gives that tangent. The probe is in material when ``theta`` exceeds
    ``probe_deg``: a cap or a shoulder inside the circle (180) closes the
    end; a face outside it (0), a coaxial bore continuing (90), or a
    countersink widening (below 90) leaves it open.

    The returned test takes the face, the cylinder's mid-depth axis point,
    axis, the signed axial offset of the end, and the radius (mm), and gives
    True (open), False (closed), or ``None`` when the faces do not decide:
    the end is not one full circle in a plane, F's tangent lies within
    ``_END_TOPOLOGY_MARGIN_DEG`` of the probe direction, or the faces along
    the circle disagree. One solid only: with several, a probe can land in a
    solid that does not touch the hole.
    """

    solids = shape.solids()
    if len(solids) != 1:
        return None

    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve2d
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED

    faces_of_edge = _faces_of_edges(solids)

    def verdict(face: Any, center: list[float], axis: list[float], offset: float, radius: float) -> bool | None:
        unit = _unit(axis)
        outward = [u if offset >= 0 else -u for u in unit]
        ring = radius - min(_END_PROBE_OFFSET, radius / 2)
        probe_deg = degrees(atan2(_END_PROBE_OFFSET, ring - radius))
        across = _faces_across_end(faces_of_edge, face, center, unit, offset, radius)
        if across is None:
            return None
        verdicts: set[bool] = set()
        for edge, other in across:
            pcurve = BRepAdaptor_Curve2d(edge, other)
            # The bare surface, not BRepGProp_Face: that one computes the
            # face's parametric bounds over every wire, and the plate face
            # around 100 holes has 101 of them.
            surface = GeomLProp_SLProps(BRep_Tool.Surface_s(other), 1, 1e-9)
            sign = -1.0 if other.Orientation() == TopAbs_REVERSED else 1.0
            start, end = pcurve.FirstParameter(), pcurve.LastParameter()
            for fraction in (0.0, 0.5, 1.0):
                uv = pcurve.Value(start + fraction * (end - start))
                surface.SetParameters(uv.X(), uv.Y())
                if not surface.IsNormalDefined():  # pragma: no cover - no singular point lies on a circle of positive radius
                    return None
                offset_from_axis = [p - c for p, c in zip(vector_from(surface.Value().Coord()), center, strict=True)]
                radial = _unit([d - _dot(offset_from_axis, unit) * u for d, u in zip(offset_from_axis, unit, strict=True)])
                n = [sign * component for component in vector_from(surface.Normal().Coord())]
                theta = degrees(atan2(-_dot(n, radial), _dot(n, outward)))
                if theta <= -90:
                    theta += 360
                if abs(theta - probe_deg) <= _END_TOPOLOGY_MARGIN_DEG:
                    return None
                verdicts.add(theta < probe_deg)
        if len(verdicts) != 1:
            return None
        return verdicts.pop()

    return verdict


def _faces_of_edges(solids: list[Any]) -> Any:
    """OCCT map from each edge of some build123d solids to the faces it
    bounds."""

    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    faces_of_edge = TopTools_IndexedDataMapOfShapeListOfShape()
    for solid in solids:
        # Adds to the map; it does not clear it.
        TopExp.MapShapesAndAncestors_s(solid.wrapped, TopAbs_EDGE, TopAbs_FACE, faces_of_edge)
    return faces_of_edge


def _faces_across_end(
    faces_of_edge: Any, face: Any, center: list[float], unit: list[float], offset: float, radius: float
) -> list[tuple[Any, Any]] | None:
    """Each circle edge of a cylindrical face at one end, with the face on
    its other side; ``None`` unless those edges make one full circle.

    ``center`` is the cylinder's mid-depth axis point, ``unit`` its unit
    axis, ``offset`` the signed axial distance to the end, and ``radius``
    the cylinder radius (mm). An edge belongs to the end when its centre and
    radius agree within ``_END_EDGE_TOLERANCE``.
    """

    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    covered = 0.0
    across = []
    explorer = TopExp_Explorer(face.wrapped, TopAbs_EDGE)
    while explorer.More():
        edge = TopoDS.Edge_s(explorer.Current())
        explorer.Next()
        curve = BRepAdaptor_Curve(edge)
        if curve.GetType() != GeomAbs_Circle:
            continue  # the seam, or an end that is not a circle
        circle = curve.Circle()
        along = _dot([e - c for e, c in zip(vector_from(circle.Location().Coord()), center, strict=True)], unit)
        if abs(along - offset) > _END_EDGE_TOLERANCE or abs(circle.Radius() - radius) > _END_EDGE_TOLERANCE:
            continue  # the other end
        covered += curve.LastParameter() - curve.FirstParameter()
        if not faces_of_edge.Contains(edge):
            return None  # a face outside every solid, as in a bare shell
        # First/Last, not iteration: iterating an OCP list costs 0.3 ms.
        ancestors = faces_of_edge.FindFromKey(edge)
        if ancestors.Size() != 2:  # pragma: no cover - an edge of a valid solid bounds exactly two faces
            return None
        first = ancestors.First()
        across.append((edge, TopoDS.Face_s(ancestors.Last() if first.IsSame(face.wrapped) else first)))
    if covered < 2 * pi - _FULL_TURN_TOLERANCE:
        return None
    return across


def _end_closure(shape: Any) -> Callable[[Any, list[float], list[float], float, float], bool]:
    """Return a test of whether the surface beyond a hole's end comes inside
    the end circle, which closes the end (ADR 0066; LOG.md 2026-12-01, the
    ball-end and sharp-point item).

    The rule: an end is closed when every face across its end circle is a
    cone, sphere, or torus about the hole's axis that lies wholly beyond the
    end and within the circle's radius of the axis. Such a face comes inside
    the circle, to the axis (a ball end, a drill point of any angle) or to a
    narrower circle (a fillet down to a floor, a conical step down to a
    narrower bore, a taper), and the cylinder ends there as it ends on a flat
    floor or an annular shoulder. A face that grows past the circle (a
    countersink, a filleted mouth, a spherical cavity) or any other face (a
    cross bore, a plane around the circle) does not close the end.

    The probes of :func:`_end_is_open` answer the question 1e-3 mm beyond
    the end, where a surface that leaves the wall tangentially, or at less
    than 45 degrees to the axis, has not yet reached the ring they test.
    This test looks at the whole face instead.

    The returned test takes the hole's cylindrical face, its mid-depth axis
    point, axis, the signed axial offset of the end, and the radius (mm), and
    gives True when the end is closed this way. It holds for shapes of
    several solids: the face across the circle is in the hole's own solid,
    and another solid can only add material.
    """

    faces_of_edge = _faces_of_edges(shape.solids())

    def closes_inward(face: Any, center: list[float], axis: list[float], offset: float, radius: float) -> bool:
        unit = _unit(axis)
        across = _faces_across_end(faces_of_edge, face, center, unit, offset, radius)
        if across is None:
            return False
        outward = [u if offset >= 0 else -u for u in unit]
        end_center = [c + offset * u for c, u in zip(center, unit, strict=True)]
        return all(_inside_beyond(other, end_center, outward, radius) for _, other in across)

    return closes_inward


def _inside_beyond(face: Any, end_center: list[float], outward: list[float], radius: float) -> bool:
    """True when a ``TopoDS_Face`` is a cone, sphere, or torus about the line
    through ``end_center`` along ``outward`` (a unit vector) that lies beyond
    the plane through ``end_center``, within ``radius`` (mm) of the line, and
    somewhere inside ``radius``. See :func:`_end_closure`.
    """

    from OCP.BRep import BRep_Tool
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus
    from OCP.GeomAdaptor import GeomAdaptor_Surface

    # The bare surface (located), not BRepAdaptor_Surface: that one reads the
    # face's bounds over every wire, and the plate face around 100 holes has
    # 101 of them.
    adaptor = GeomAdaptor_Surface(BRep_Tool.Surface_s(face))
    surface_type = adaptor.GetType()
    if surface_type == GeomAbs_Cone:
        # A right circular cone holds no circles but those about its own
        # axis, so this one is about the hole's axis. Its radius and axial
        # position are linear in v (see _cone_feature), so the two v bounds
        # bound the face.
        cone = adaptor.Cone()
        origin = vector_from(cone.Location().Coord())
        direction = vector_from(cone.Axis().Direction().Coord())
        semi_angle = cone.SemiAngle()
        _, _, v_min, v_max = BRepTools.UVBounds_s(face)
        ends = [
            (
                cone.RefRadius() + v * sin(semi_angle),
                _dot([o + v * cos(semi_angle) * d - e for o, d, e in zip(origin, direction, end_center, strict=True)], outward),
            )
            for v in (v_min, v_max)
        ]
        beyond_and_within = all(along >= -_END_EDGE_TOLERANCE and rho <= radius + _END_EDGE_TOLERANCE for rho, along in ends)
        return beyond_and_within and any(rho < radius - _END_EDGE_TOLERANCE for rho, _ in ends)
    if surface_type == GeomAbs_Torus:
        # A torus also holds circles about other lines, its meridians: a bore
        # can run end-on into a toroidal bend.
        torus = adaptor.Torus()
        offset = [p - e for p, e in zip(vector_from(torus.Location().Coord()), end_center, strict=True)]
        along = _dot(offset, outward)
        off_line = sqrt(max(_dot(offset, offset) - along * along, 0.0))
        if not _axes_parallel(vector_from(torus.Axis().Direction().Coord()), outward) or off_line > _END_EDGE_TOLERANCE:
            return False
    elif surface_type != GeomAbs_Sphere:
        return False
    # A sphere through a circle about the axis is centred on the axis. A
    # sphere or torus face cannot stay at one radius from its axis, so one
    # that fits within the radius comes inside it. Its box in a frame along
    # the axis bounds it.
    from build123d import Face, Plane

    frame = Plane(origin=tuple(end_center), z_dir=tuple(outward))
    box = _bbox_dict(frame.to_local_coords(Face(face)).bounding_box())
    reach = max(abs(value) for value in (*box["min"][:2], *box["max"][:2]))
    return box["min"][2] >= -_END_EDGE_TOLERANCE and reach <= radius + _END_EDGE_TOLERANCE


def _cylinder_of(face: Any) -> tuple[list[float], list[float], float] | None:
    """A point on a cylindrical face's axis (mm), the axis direction (unit
    vector), and the radius (mm); ``None`` when the surface is not a cylinder.

    Read from OCCT's surface adaptor, which applies the face location and
    looks through a ``Geom_RectangularTrimmedSurface``. build123d's
    ``Face.radius`` and ``Face.axis_of_rotation`` return ``None`` for a
    trimmed cylinder, which a boolean can leave behind (a slot cut by a box
    and two cylinders), although ``geom_type`` still says CYLINDER. Every
    cylinder read goes through here so no read site can miss that case.
    """

    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

    adaptor = BRepAdaptor_Surface(face.wrapped)
    if adaptor.GetType() != GeomAbs_Cylinder:
        return None
    cylinder = adaptor.Cylinder()
    position = vector_from(cylinder.Location().Coord())
    direction = vector_from(cylinder.Axis().Direction().Coord())
    return position, direction, float(cylinder.Radius())


def _plane_feature(face: Any, label: str, index: int) -> dict[str, Any]:
    """Create a planar datum feature from a planar face."""

    bbox = _bbox_dict(face.bounding_box())
    try:
        normal = vector_from(face.normal_at())
    except Exception:
        normal = [0.0, 0.0, 0.0]
    return {
        "id": f"feat.auto_{label}_planar_datum_{index}",
        "kind": "planar_datum",
        "source_object": f"obj.{label}",
        "center": _center_from_bbox(bbox),
        "normal": normal,
        "area": float(face.area),
        "bbox": bbox,
        "detected": True,
    }


def _cone_feature(face: Any, label: str) -> tuple[dict[str, Any], list[float]] | None:
    """Measure a conical face; ``None`` when it is not a full revolution.

    Returns the feature record (ADR 0073 fields, without ``id``) and the
    centre of the cone's narrow end on its axis (mm), which
    :func:`_countersink_target` needs. Every value comes from the cone
    surface and the face's parametric range, so it does not depend on the
    pose: OCCT's cone at parameters (u, v) has radius ``R + v sin(a)`` at axial
    distance ``v cos(a)`` from its reference point, for semi-angle ``a``.
    """

    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools

    u_min, u_max, v_min, v_max = BRepTools.UVBounds_s(face.wrapped)
    if u_max - u_min < 2 * pi - _FULL_TURN_TOLERANCE:
        return None
    cone = BRepAdaptor_Surface(face.wrapped).Cone()
    semi_angle = cone.SemiAngle()
    reference_radius = cone.RefRadius()
    origin = vector_from(cone.Location().Coord())
    direction = vector_from(cone.Axis().Direction().Coord())

    def radius_at(v: float) -> float:
        return reference_radius + v * sin(semi_angle)

    def point_at(v: float) -> list[float]:
        return [o + v * cos(semi_angle) * d for o, d in zip(origin, direction, strict=True)]

    v_narrow, v_wide = (v_min, v_max) if radius_at(v_min) <= radius_at(v_max) else (v_max, v_min)
    # The radius grows along the surface direction when the semi-angle is
    # positive; the record's axis always points from the narrow end to the wide.
    axis = direction if semi_angle > 0 else [-d for d in direction]
    minor = 2 * max(radius_at(v_narrow), 0.0)
    convex = _is_convex(face, axis, origin)
    feature: dict[str, Any] = {
        "kind": "conical_boss" if convex else "conical_hole",
        "source_object": f"obj.{label}",
        "center": point_at((v_min + v_max) / 2),
        "axis": axis,
        "diameter_major": 2 * radius_at(v_wide),
        # A cone that reaches its apex computes a round-off residue here.
        "diameter_minor": minor if minor >= 1e-6 else 0.0,
        "included_angle_deg": degrees(2 * abs(semi_angle)),
        "height" if convex else "depth": (v_max - v_min) * cos(semi_angle),
        "convex": convex,
        "detected": True,
    }
    return feature, point_at(v_narrow)


def _countersink_target(
    sink: dict[str, Any], narrow_center: list[float], bores: list[tuple[dict[str, Any], list[list[float]]]]
) -> str | None:
    """Id of the bore a conical hole countersinks, or ``None`` (ADR 0073).

    ``bores`` pairs each detected ``cylindrical_hole`` of the same part with
    the centres of its two end circles (mm). The cone's narrow circle must
    coincide with one of those end circles: same diameter, parallel axes,
    and the same centre. Coincident centres on parallel axes put the two
    axes on one line.
    """

    for bore, ends in bores:
        if abs(bore["diameter"] - sink["diameter_minor"]) > _COUNTERSINK_TOLERANCE:
            continue
        if not _axes_parallel(bore["axis"], sink["axis"]):
            continue
        if any(
            sqrt(sum((e - n) ** 2 for e, n in zip(end, narrow_center, strict=True))) <= _COUNTERSINK_TOLERANCE
            for end in ends
        ):
            return str(bore["id"])
    return None


def _countersink_targets(
    sinks: list[tuple[dict[str, Any], list[float]]], bores: list[tuple[dict[str, Any], list[list[float]]]]
) -> list[str | None]:
    """:func:`_countersink_target` for each (conical hole, narrow-end centre)
    in ``sinks``, in order, with the same answers.

    A bore can match only when one of its end centres lies within
    ``_COUNTERSINK_TOLERANCE`` of the narrow-end centre, so each coordinate
    differs by at most one tolerance. With bore ends indexed in cubes of
    that size, the bores to check are those indexed in the 27 cubes around
    the narrow end. They are checked in their order in ``bores``, so the
    first match is the one the full loop finds. Checking every pair was
    quadratic in the number of holes (LOG.md 2026-12-01, item D16).
    """

    def cube(point: list[float]) -> tuple[int, ...]:
        return tuple(floor(value / _COUNTERSINK_TOLERANCE) for value in point)

    index: dict[tuple[int, ...], list[int]] = {}
    for position, (_, ends) in enumerate(bores):
        for end in ends:
            index.setdefault(cube(end), []).append(position)
    targets: list[str | None] = []
    for sink, narrow_center in sinks:
        x, y, z = cube(narrow_center)
        nearby = {
            position
            for dx, dy, dz in product((-1, 0, 1), repeat=3)
            for position in index.get((x + dx, y + dy, z + dz), [])
        }
        targets.append(_countersink_target(sink, narrow_center, [bores[position] for position in sorted(nearby)]))
    return targets


def _axes_parallel(axis_a: list[float], axis_b: list[float]) -> bool:
    """True when two direction vectors point along the same line (either sense)."""

    dot = sum(a * b for a, b in zip(axis_a, axis_b, strict=True))
    norm_a = sqrt(sum(a * a for a in axis_a))
    norm_b = sqrt(sum(b * b for b in axis_b))
    if norm_a == 0 or norm_b == 0:
        return False
    return abs(dot) >= norm_a * norm_b * (1 - 1e-4)


def _same_axis_line(cyl_a: dict[str, Any], cyl_b: dict[str, Any]) -> bool:
    """True when two partial cylinders share one axis of rotation LINE.

    Not merely a parallel direction: the two axis positions must also lie on the
    same line, i.e. the vector between them is parallel to the (shared) direction
    (its perpendicular component is ~0). This is the geometric signature of the
    inner and outer faces of one bent ribbon, which are concentric about a common
    bend centre — a real obround slot's two ends sit on parallel but DISPLACED
    axes, so they never share a line.
    """

    if not _axes_parallel(cyl_a["axis"], cyl_b["axis"]):
        return False
    axis = cyl_a["axis"]
    norm = sqrt(sum(component * component for component in axis))
    if norm == 0:
        return False
    unit = [component / norm for component in axis]
    delta = [pa - pb for pa, pb in zip(cyl_a["axis_pos"], cyl_b["axis_pos"], strict=True)]
    along = sum(d * u for d, u in zip(delta, unit, strict=True))
    perpendicular_squared = sum(d * d for d in delta) - along * along
    return sqrt(max(perpendicular_squared, 0.0)) <= 1e-3


def _bend_arc_flags(partial_cylinders: list[dict[str, Any]], bend_radii: list[float]) -> list[bool]:
    """Mark partial cylinders that are bend-region arcs, not slot ends (D-023).

    A folded bend region is an annular sector whose inner face (radius
    ``inside_radius``, ADR 0075) and outer face (``inside_radius + t``) are two
    partial cylinders that are **concentric** (share one axis line,
    :func:`_same_axis_line`) but have **different radii**. A real obround slot's
    two ends have EQUAL radii on displaced axes, so they never form such a pair.
    A partial cylinder is therefore a bend arc when some other partial cylinder
    is concentric with it at a different radius.

    The pair is additionally corroborated against the part's published bend table:
    with the measured wall thickness ``t = |r_outer - r_inner|`` (the arc pair spans
    exactly one wall), the inner radius must fall within ``0.5*t`` of some bend's
    ``inside_radius``. The margin dates from the model before ADR 0075, whose
    inner radius was ``inside_radius + (k - 0.5)*t``; the radii are now equal.
    This ties suppression to the bend features and derives thickness from the
    geometry itself, so no external thickness is needed here.

    A bend with ``inside_radius`` 0 has no inner face, only the outer arc, so
    it forms no pair. On a part that publishes such a bend, a **convex** partial
    cylinder is that outer arc: a slot end is always concave (the material
    surrounds it), so this never hides a real slot.
    """

    flags = [False] * len(partial_cylinders)
    has_sharp_bend = any(bend_radius <= 1e-3 for bend_radius in bend_radii)
    for i, cyl in enumerate(partial_cylinders):
        if has_sharp_bend and cyl["convex"]:
            flags[i] = True
            continue
        for j, other in enumerate(partial_cylinders):
            if i == j:
                continue
            radius_gap = abs(cyl["radius"] - other["radius"])
            if radius_gap <= 1e-3:
                continue  # Equal radius -> a slot-end partner, not inner/outer.
            if not _same_axis_line(cyl, other):
                continue  # Not concentric -> not one bent ribbon's two faces.
            inner_radius = min(cyl["radius"], other["radius"])
            if any(abs(bend_radius - inner_radius) <= 0.5 * radius_gap + 1e-3 for bend_radius in bend_radii):
                flags[i] = True
                break
    return flags


def _opposed_ends(left: dict[str, Any], right: dict[str, Any]) -> list[float] | None:
    """Unit vector from ``left``'s axis line to ``right``'s, across the axis,
    when the two partial cylinders are concave and bulge away from each other
    along it, as the two ends of one obround slot do; otherwise ``None``.

    Radius and alignment alone pair the wrong faces: the ends of two
    different slots, the two arcs of a hole split by a slit (concentric),
    and two rounded corners of a plate (convex: a slot end is surrounded by
    material). A slot end's arc midpoint (its ``center``) lies one radius
    beyond its axis, away from the other end; half a radius is far above
    round-off and below any arc that is not turned away.
    """

    if left["convex"] or right["convex"]:
        return None
    unit = _unit(left["axis"])
    delta = [r - lf for r, lf in zip(right["axis_pos"], left["axis_pos"], strict=True)]
    along = _dot(delta, unit)
    across = [d - along * u for d, u in zip(delta, unit, strict=True)]
    if sqrt(_dot(across, across)) <= 1e-4:
        return None  # concentric: one feature's faces, not two ends
    direction = _unit(across)

    def bulge(end: dict[str, Any]) -> float:
        return _dot([c - p for c, p in zip(end["center"], end["axis_pos"], strict=True)], direction)

    if bulge(left) > -left["radius"] / 2 or bulge(right) < right["radius"] / 2:
        return None
    return direction


def _slot_features(partial_cylinders: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    """Detect simple obround through slots from pairs of partial cylindrical
    end faces (``partial_cylinders`` as built by
    :func:`_detected_topology_features`).

    A slot record has ``center`` (midpoint of the two ends' arc midpoints),
    ``axis`` (unit elongation direction, from the first end in face order to
    the second), ``width`` (twice the end radius), and ``length`` (between
    the two arc midpoints along ``axis``, so end to end overall), in mm.

    Pairs whose elongation lies along X, Y, or Z are found first, measured
    in world coordinates, so their records do not depend on this function's
    general path. The ends left over are then paired in any pose: parallel
    axes, equal radii, arc midpoints level across the elongation, and the
    arcs turned away from each other (:func:`_opposed_ends`, which both
    passes require).
    """

    slots: list[dict[str, Any]] = []
    used: set[int] = set()

    def record(left: dict[str, Any], right: dict[str, Any], axis: list[float], length: float) -> dict[str, Any]:
        return {
            "kind": "slot",
            "source_object": f"obj.{label}",
            "center": [(left["center"][index] + right["center"][index]) / 2 for index in range(3)],
            "axis": axis,
            "width": left["radius"] * 2,
            "length": length,
            "through": True,
            "detected": True,
        }

    for left_index, left in enumerate(partial_cylinders):
        if left_index in used:
            continue
        for right_index, right in enumerate(partial_cylinders[left_index + 1 :], start=left_index + 1):
            if right_index in used:
                continue
            if not _is_close(left["radius"], right["radius"], 1e-4):
                continue
            if left["axis_index"] != right["axis_index"] or not left["through"] or not right["through"]:
                continue

            delta = [right["center"][axis] - left["center"][axis] for axis in range(3)]
            slot_axis = _dominant_axis(delta)
            stable_axes = [axis for axis in range(3) if axis not in {left["axis_index"], slot_axis}]
            if any(not _is_close(left["center"][axis], right["center"][axis], 1e-4) for axis in stable_axes):
                continue
            if _opposed_ends(left, right) is None:
                continue

            principal = [
                1.0 if axis == slot_axis and delta[axis] >= 0 else -1.0 if axis == slot_axis else 0.0 for axis in range(3)
            ]
            slots.append(record(left, right, principal, abs(delta[slot_axis])))
            used.update({left_index, right_index})
            break

    for left_index, left in enumerate(partial_cylinders):
        if left_index in used:
            continue
        for right_index, right in enumerate(partial_cylinders[left_index + 1 :], start=left_index + 1):
            if right_index in used:
                continue
            if not _is_close(left["radius"], right["radius"], 1e-4) or not left["through"] or not right["through"]:
                continue
            if not _axes_parallel(left["axis"], right["axis"]):
                continue
            direction = _opposed_ends(left, right)
            if direction is None:
                continue
            delta = [r - lf for r, lf in zip(right["center"], left["center"], strict=True)]
            unit = _unit(left["axis"])
            level = [
                unit[1] * direction[2] - unit[2] * direction[1],
                unit[2] * direction[0] - unit[0] * direction[2],
                unit[0] * direction[1] - unit[1] * direction[0],
            ]
            if abs(_dot(delta, level)) > 1e-4:
                continue
            slots.append(record(left, right, direction, abs(_dot(delta, direction))))
            used.update({left_index, right_index})
            break

    for index, feature in enumerate(slots, start=1):
        feature["id"] = f"feat.auto_{label}_slot_{index}"
    return slots


def _detected_topology_features(
    shape: Any, label: str, bend_radii: list[float] | None = None
) -> list[dict[str, Any]]:
    """Detect planar datums, cylindrical and conical holes and bosses, and
    simple slots.

    ``bend_radii`` is the list of published bend ``inside_radius`` values for this
    part (empty/None for a non-sheet-metal part). When present, partial-cylinder
    faces that are folded bend arcs are excluded from obround-slot detection so the
    bend regions do not masquerade as phantom slots (D-023, ADR 0044).
    """

    detected: list[dict[str, Any]] = []
    partial_cylinders: list[dict[str, Any]] = []
    # For countersink_of (ADR 0073): each conical hole with its narrow-end
    # centre, and each cylindrical hole with its two end centres.
    sinks: list[tuple[dict[str, Any], list[float]]] = []
    bores: list[tuple[dict[str, Any], list[list[float]]]] = []
    plane_index = 1
    # Built once, and only when a concave cylinder needs its ends tested
    # (ADR 0066).
    inside: _MaterialTest | None = None
    topology: Callable[[Any, list[float], list[float], float, float], bool | None] | None = None
    closure: Callable[[Any, list[float], list[float], float, float], bool] | None = None

    for face in shape.faces():
        geom_type = str(getattr(face, "geom_type", ""))
        if geom_type.endswith("PLANE"):
            detected.append(_plane_feature(face, label, plane_index))
            plane_index += 1
            continue
        if geom_type.endswith("CONE"):
            measured = _cone_feature(face, label)
            if measured is not None:
                detected.append(measured[0])
                if measured[0]["kind"] == "conical_hole":
                    sinks.append(measured)
            continue
        if not geom_type.endswith("CYLINDER"):
            continue

        measured_cylinder = _cylinder_of(face)
        if measured_cylinder is None:
            # Unreachable for a real face, whose geom_type comes from the same
            # adaptor; skipping keeps a face that cannot be measured from
            # failing the whole part.
            continue
        axis_position, axis, radius = measured_cylinder
        axis_index = _dominant_axis(axis)
        # A full cylinder spans one diameter across its axis: a bounding-box
        # test that needs a box aligned with the cylinder axis, as do the axial
        # extent and the axis point. Detection runs on the PLACED part, and a
        # placement can tilt the axis off X/Y/Z; the world box then measures
        # none of these, and two tilted holes were reported as one phantom
        # slot. A tilted cylinder is therefore measured in a frame whose Z is
        # its own axis. The principal-axis branch keeps the world box so
        # existing records stay identical.
        if _is_principal_axis(axis):
            face_bbox = _bbox_dict(face.bounding_box())
            extent = face_bbox["size"][axis_index]
            full_cylinder = _is_full_cylindrical_face(face_bbox, radius, axis_index)
            full_center = _center_from_bbox(face_bbox)
        else:
            from build123d import Plane, Vector

            frame = Plane(origin=(0, 0, 0), z_dir=tuple(axis))
            face_bbox = _bbox_dict(frame.to_local_coords(face).bounding_box())
            extent = face_bbox["size"][2]
            full_cylinder = _is_full_cylindrical_face(face_bbox, radius, 2)
            full_center = vector_from(frame.from_local_coords(Vector(*_center_from_bbox(face_bbox))))
        center = full_center if full_cylinder else vector_from(face.center())
        if full_cylinder:
            # ADR 0066: the side the material is on decides hole or boss, and
            # a hole is through when both of its ends are open.
            convex = _is_convex(face, axis, axis_position)
            through = False
            if not convex:
                if inside is None or closure is None:
                    inside = _MaterialTest(shape)
                    topology = _end_topology(shape)
                    closure = _end_closure(shape)
                through = all(
                    _end_is_open(
                        inside,
                        center,
                        axis,
                        sense * extent / 2,
                        radius,
                        None if topology is None else partial(topology, face, center, axis, sense * extent / 2, radius),
                        partial(closure, face, center, axis, sense * extent / 2, radius),
                    )
                    for sense in (1.0, -1.0)
                )
            feature: dict[str, Any] = {
                "kind": "cylindrical_boss" if convex else "cylindrical_hole",
                "source_object": f"obj.{label}",
                "center": center,
                "axis": axis,
                "diameter": radius * 2,
                "convex": convex,
                "through": through,
                "detected": True,
            }
            if convex:
                feature["height"] = extent
            elif not through:
                feature["depth"] = extent
            else:
                # ADR 0086: the wall this hole passes through, so min_web can
                # tell holes in one wall from holes in two.
                feature["length"] = extent
            if not convex:
                bores.append(
                    (feature, [[c + sense * extent / 2 * u for c, u in zip(center, _unit(axis), strict=True)] for sense in (1.0, -1.0)])
                )
            detected.append(feature)
        else:
            partial_cylinders.append(
                {
                    "center": center,
                    "axis": axis,
                    # Position of a point on the axis of rotation LINE, used to tell
                    # concentric bend-arc faces (same line) from displaced slot ends.
                    "axis_pos": axis_position,
                    "axis_index": axis_index,
                    "radius": radius,
                    "through": extent > 1e-5,
                    # Tells a sharp bend's outer arc from a slot end.
                    "convex": _is_convex(face, axis, axis_position),
                }
            )

    # On a sheet-metal part, drop the bend-region arcs before slot pairing so the
    # folded bends do not detect as phantom obround slots (D-023). A flat part has
    # no bend features (empty ``bend_radii``), so every partial cylinder survives.
    slot_candidates = partial_cylinders
    if bend_radii:
        arc_flags = _bend_arc_flags(partial_cylinders, bend_radii)
        slot_candidates = [cyl for cyl, is_arc in zip(partial_cylinders, arc_flags, strict=True) if not is_arc]
    detected.extend(_slot_features(slot_candidates, label))
    id_counters: dict[str, int] = {}
    for feature in detected:
        id_counters[feature["kind"]] = id_counters.get(feature["kind"], 0) + 1
        feature.setdefault("id", f"feat.auto_{label}_{feature['kind']}_{id_counters[feature['kind']]}")
    for (sink, _), target in zip(sinks, _countersink_targets(sinks, bores), strict=True):
        if target is not None:
            sink["countersink_of"] = target
    return detected


def _auto_detect_features(
    diagnostics: dict[str, Any], run_dir: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load STEP exports and return detected features plus ingestion warnings.

    Each export is guarded individually: a corrupt or truncated STEP file must
    degrade detection for that one object, not abort the whole inspection (and,
    since the worker inspects inside its main try-block, not convert a
    successful build into a failed run). ``import_step`` on garbage can either
    raise or quietly return an *empty* shape depending on the OCCT version, so
    an import that yields no faces is treated as the same failure.
    """

    step_exports = _step_exports(diagnostics, run_dir)
    if not step_exports:
        # No STEP file means nothing to detect; skip the 2 s kernel import (ADR 0077).
        return [], []
    try:
        from build123d import import_step
    except Exception:
        return [], []

    # Map each part label to its published bend inside-radii (ADR 0033 emits a
    # kind="bend" feature per bend). A part with bends is a sheet-metal part whose
    # folded bend arcs must be kept out of obround-slot detection (D-023).
    bend_radii_by_label: dict[str, list[float]] = {}
    for feature in diagnostics.get("features", []):
        if feature.get("kind") != "bend":
            continue
        source = feature.get("source_object")
        if not isinstance(source, str) or not source.startswith("obj."):
            continue
        radius = feature.get("inside_radius", feature.get("radius"))
        if radius is None:
            continue
        bend_radii_by_label.setdefault(source.split(".", 1)[1], []).append(float(radius))

    detected: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for export in step_exports:
        try:
            shape = import_step(export["path"])
            if not list(shape.faces()):
                raise ValueError("STEP import produced no geometry")
            label = export.get("label", "object")
            detected.extend(
                _detected_topology_features(shape, label, bend_radii_by_label.get(label))
            )
        except Exception as exc:
            warnings.append(
                {
                    "type": "feature_detection_failed",
                    "label": export.get("label"),
                    "path": export["path"],
                    "message": str(exc),
                }
            )
    return detected, warnings


def _coerce_point(value: Any) -> list[float] | None:
    """Return a 3-component float point, or ``None`` when malformed.

    Explicit ``publish_feature`` properties are arbitrary user data, so the
    matcher validates instead of assuming the spatial schema.
    """

    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        return [float(component) for component in value]
    except (TypeError, ValueError):
        return None


def _sizes_match(explicit: dict[str, Any], detected: dict[str, Any]) -> bool:
    """Compare size properties present on both features within tolerance."""

    for name, tolerance in _DEDUP_SIZE_TOLERANCES.items():
        if name in explicit and name in detected:
            try:
                mismatch = abs(float(explicit[name]) - float(detected[name]))
            except (TypeError, ValueError):
                return False
            if mismatch > tolerance:
                return False
    return True


def _center_distance(explicit_center: list[float], detected: dict[str, Any]) -> float:
    """Distance from an explicit center to the detected feature's location.

    Cylindrical and conical features are identified by their axis line: the component of
    the offset along the detected axis is discarded because publications may
    place the "center" at either face or at mid-depth. Other kinds compare
    plain point-to-point distance.
    """

    detected_center = detected["center"]
    delta = [explicit_c - detected_c for explicit_c, detected_c in zip(explicit_center, detected_center, strict=True)]
    on_axis_line = detected.get("kind") in _AXIAL_KINDS or detected.get("kind") in _CONICAL_KINDS
    axis = _coerce_point(detected.get("axis")) if on_axis_line else None
    if axis is not None:
        length = sqrt(sum(component * component for component in axis))
        if length > 0:
            unit = [component / length for component in axis]
            axial = sum(d * a for d, a in zip(delta, unit, strict=True))
            radial_squared = sum(d * d for d in delta) - axial * axial
            return sqrt(max(radial_squared, 0.0))
    return sqrt(sum(d * d for d in delta))


def _is_duplicate(explicit: dict[str, Any], detected: dict[str, Any]) -> bool:
    """Decide whether a detected feature re-observes an explicit publication."""

    if explicit.get("kind") != detected.get("kind"):
        return False
    # Features that name different source objects are physically distinct parts'
    # features and must never be merged, even when coaxial. Two plates stacked
    # for bolting (ADR 0014) have aligned holes whose axes coincide, so the
    # axis-line matching below would otherwise collapse one part's holes into the
    # other's. An explicit publication without a source_object is unconstrained
    # here so ADR 0012's explicit/detected corroboration still applies.
    explicit_source = explicit.get("source_object")
    detected_source = detected.get("source_object")
    if explicit_source is not None and detected_source is not None and explicit_source != detected_source:
        return False
    explicit_center = _coerce_point(explicit.get("center"))
    detected_center = _coerce_point(detected.get("center"))
    if explicit_center is None or detected_center is None:
        return False
    if not _sizes_match(explicit, detected):
        return False
    return _center_distance(explicit_center, detected) <= _DEDUP_TOLERANCE


def _authored_sheet_hole_radii(
    explicit_features: list[dict[str, Any]],
) -> dict[str, list[float]]:
    """Map each folded sheet part to the radii of its authored holes (D-029).

    A source object is a folded sheet-metal part when it carries at least one
    published ``kind="bend"`` feature (ADR 0033). Its authored fastener holes are
    the ``kind="cylindrical_hole"`` publications on the same object, emitted in
    the FLAT-pattern frame by the ADR 0040 ``holes=`` API. Returning their radii
    lets :func:`_is_sheet_hole_redetection` recognise a folded-frame re-detection
    of the same bore. A part with bends but no authored holes, or holes but no
    bends, yields no entry — both gates must hold for suppression to fire.
    """

    sheet_sources = {
        feature.get("source_object")
        for feature in explicit_features
        if feature.get("kind") == "bend" and isinstance(feature.get("source_object"), str)
    }
    radii: dict[str, list[float]] = {}
    for feature in explicit_features:
        if feature.get("kind") != "cylindrical_hole":
            continue
        source = feature.get("source_object")
        if not isinstance(source, str) or source not in sheet_sources:
            continue
        diameter = feature.get("diameter")
        if diameter is None:
            continue
        try:
            radii.setdefault(source, []).append(float(diameter) / 2.0)
        except (TypeError, ValueError):
            continue
    return radii


def _is_sheet_hole_redetection(
    detected: dict[str, Any], authored_radii: dict[str, list[float]]
) -> bool:
    """True when a detected cylinder re-observes an authored sheet-metal hole.

    D-029: an authored hole (ADR 0040 ``holes=`` API) is published in the
    flat-pattern frame but is also bored out of the folded solid, so STEP
    auto-detection re-observes it in the FOLDED frame (as a ``cylindrical_hole``
    since ADR 0066; a ``cylindrical_boss`` before). That re-detection cannot
    deduplicate against the flat publication (different frame), and it
    false-positives ``hole_to_bend`` / ``hole_to_edge``.

    The discriminator is deliberately a radius match on the owning sheet part, not
    a cross-frame axis-line match: the flat and folded axes of an angled-flange
    hole genuinely differ, and reconstructing the fold transform would need the
    sheet-metal authoring data that lives outside the inspector. It is sufficient
    because a folded sheet blank's only full-cylinder faces are its authored
    bores, so a size match on such a part uniquely identifies the duplicate (same
    sheet-metal-gated reasoning ADR 0044 uses to suppress bend arcs).
    """

    if not detected.get("detected"):
        return False
    if detected.get("kind") not in _AXIAL_KINDS:  # cylindrical_hole / cylindrical_boss
        return False
    source = detected.get("source_object")
    radii = authored_radii.get(source) if isinstance(source, str) else None
    if not radii:
        return False
    diameter = detected.get("diameter")
    if diameter is None:
        return False
    try:
        radius = float(diameter) / 2.0
    except (TypeError, ValueError):
        return False
    return any(abs(radius - authored) <= _SHEET_HOLE_RADIUS_TOLERANCE for authored in radii)


def _confirm_authored_hole(merged: list[dict[str, Any]], detected: dict[str, Any]) -> str | None:
    """Mark the authored sheet hole that a suppressed re-detection corroborates.

    Emits the same ``confirmed_by_detection`` signal the ADR 0012 dedup emits, so
    an agent still learns the authored hole reached the solid even though the
    re-detection itself is dropped. Picks the first not-yet-confirmed authored hole
    of matching radius on the same source, so several equal-diameter holes are each
    confirmed at most once. Returns the id of the hole it marked, or ``None``.
    """

    source = detected.get("source_object")
    try:
        radius = float(detected["diameter"]) / 2.0
    except (KeyError, TypeError, ValueError):
        return None
    for feature in merged:
        if feature.get("kind") != "cylindrical_hole" or feature.get("detected"):
            continue
        if feature.get("source_object") != source or feature.get("confirmed_by_detection"):
            continue
        diameter = feature.get("diameter")
        if diameter is None:
            continue
        try:
            authored = float(diameter) / 2.0
        except (TypeError, ValueError):
            continue
        if abs(authored - radius) <= _SHEET_HOLE_RADIUS_TOLERANCE:
            feature["confirmed_by_detection"] = True
            return feature.get("id")
    return None


def _merge_features(
    explicit_features: list[dict[str, Any]],
    detected_features: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Combine both feature channels without double-counting geometry.

    Explicit publications are the source of truth and always survive with
    their stable ids. A detected feature that matches one of them is dropped
    and the publication is marked ``confirmed_by_detection`` so agents can
    distinguish corroborated publications from unverified intent. Unmatched
    features from either channel pass through unchanged.

    ADR 0066: the confirmed publication also gains each detected key it does
    not state (``axis``, ``through``, ``convex``, ``depth``, ...), except
    ``_MERGE_EXCLUDED_KEYS``, and lists the added keys, sorted, in
    ``detected_fields``. Matching always compares the publication as stated,
    so an added fact never changes which later detections match.

    ADR 0051 (D-029): a detected cylindrical feature that re-observes an authored
    sheet-metal hole (see :func:`_is_sheet_hole_redetection`) is dropped even when
    it does not match the flat publication point-to-point, because it lives in the
    folded frame and would false-positive the sheet DFM rules. The corroborated
    authored hole is still marked ``confirmed_by_detection``. This is gated on the
    part being a folded sheet part that carries authored holes, so non-sheet
    detection and the ADR 0012 dedup are unchanged.
    """

    merged = [dict(feature) for feature in explicit_features]
    authored_radii = _authored_sheet_hole_radii(explicit_features)
    # Detected id -> id of the feature that took its place (None: nothing
    # did), so a ``countersink_of`` never names a dropped detection (ADR 0073).
    successors: dict[str, str | None] = {}
    for detected in detected_features:
        index = next(
            (position for position, stated in enumerate(explicit_features) if _is_duplicate(stated, detected)),
            None,
        )
        if index is not None:
            match = merged[index]
            match["confirmed_by_detection"] = True
            successors[detected.get("id", "")] = match.get("id")
            added = [
                key for key in detected if key not in match and key not in _MERGE_EXCLUDED_KEYS
            ]
            if added:
                match.update({key: detected[key] for key in added})
                match["detected_fields"] = sorted({*match.get("detected_fields", []), *added})
            continue
        if _is_sheet_hole_redetection(detected, authored_radii):
            # Drop the folded-frame duplicate; corroborate the authored hole.
            successors[detected.get("id", "")] = _confirm_authored_hole(merged, detected)
            continue
        merged.append(detected)
    _redirect_countersinks(merged, successors)
    return merged


def _redirect_countersinks(merged: list[dict[str, Any]], successors: dict[str, str | None]) -> None:
    """Point each detected ``countersink_of`` at the feature that absorbed its
    bore, or remove it when no feature did (ADR 0073).

    Only a value detection supplied is rewritten (on a detected record, or one
    listed in ``detected_fields``); a value a publication states is kept.
    """

    for feature in merged:
        target = feature.get("countersink_of")
        if not isinstance(target, str) or target not in successors:
            continue
        fields = feature.get("detected_fields", [])
        if not feature.get("detected") and "countersink_of" not in fields:
            continue
        successor = successors[target]
        if successor is not None:
            feature["countersink_of"] = successor
            continue
        del feature["countersink_of"]
        if "countersink_of" in fields:
            fields.remove("countersink_of")
            if not fields:
                del feature["detected_fields"]


def _coerce_matrix(value: Any) -> list[list[float]] | None:
    """Return a 3x3 float matrix, or ``None`` when malformed.

    Guards the assembly-inertia aggregation (ADR 0036) against a part whose
    ``matrix_of_inertia`` is absent or the wrong shape: such a part cannot
    contribute its spin term, so the aggregate must decline rather than
    silently under-report.
    """

    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    matrix: list[list[float]] = []
    for row in value:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            return None
        try:
            matrix.append([float(component) for component in row])
        except (TypeError, ValueError):
            return None
    return matrix


def _aggregate_inertia(
    parts: list[tuple[float, list[float], float | None, list[list[float]]]],
    center_of_mass: list[float],
    all_have_density: bool,
) -> list[list[float]]:
    """Compose an aggregate inertia tensor about the assembly center of mass.

    Each part carries a unit-density geometric tensor ``G`` (mm^5, about its own
    centroid, world axes; ADR 0015 computes it on the *placed* object so no
    body-frame rotation is hidden). Because every ``G`` is already in world axes,
    aggregation needs no rotation — only density scaling and a parallel-axis
    *translation*:

        I  =  sum_i [ w_i * G_i  +  m_i * ( |d_i|^2 * E3  -  d_i (x) d_i ) ]

    with ``d_i = c_i - com``. When every part has a density (``all_have_density``)
    the weights are physical (``w_i = rho_i``, ``m_i = rho_i * V_i``) and the
    result is a mass moment in g*mm^2; otherwise the volume itself is the weight
    (``w_i = 1``, ``m_i = V_i``) and the result is a geometric second moment in
    mm^5 — the inertial analogue of the volume-weighted center of mass, so the
    two degrade together (see ADR 0036).
    """

    tensor = [[0.0, 0.0, 0.0] for _ in range(3)]
    for volume, center, density, geometric in parts:
        if all_have_density:
            # density is guaranteed non-None in this branch (all_have_density).
            weight = float(density)  # type: ignore[arg-type]
            point_mass = weight * volume
        else:
            weight = 1.0
            point_mass = volume

        offset = [center[axis] - center_of_mass[axis] for axis in range(3)]
        d_squared = sum(component * component for component in offset)
        for i in range(3):
            for j in range(3):
                # Scaled own-centroid spin term plus the parallel-axis transfer.
                identity = 1.0 if i == j else 0.0
                transfer = point_mass * (d_squared * identity - offset[i] * offset[j])
                tensor[i][j] += weight * geometric[i][j] + transfer
    return tensor


def _assembly_center_of_mass(
    objects: list[dict[str, Any]], include_roles: list[str] | None = None
) -> dict[str, Any] | None:
    """Mass-weighted center of mass (and inertia) across published part objects.

    Each contributing part needs a positive ``mass_properties.volume`` and a
    3-vector ``mass_properties.center_of_mass``. A part's weight is
    ``density * volume`` when a positive ``metadata.density`` is present, else its
    volume (a uniform-density approximation). Weighting is reported as ``"mass"``
    only when *every* contributing part supplied a positive density, otherwise
    ``"volume"`` — so a uniform-density guess is never silently presented as a
    true mass center. ADR 0035's material table supplies real densities; until
    then this degrades gracefully. Returns ``None`` when no part qualifies.

    ADR 0036 adds an aggregate ``inertia`` tensor about the assembly center of
    mass, composed by :func:`_aggregate_inertia` from the same qualifying parts
    so the center of mass and the inertia are always mutually consistent. The
    ``inertia`` block is emitted only when *every* qualifying part exposes a valid
    3x3 ``matrix_of_inertia`` — otherwise the aggregate would omit a part's spin
    term and under-report, so it is dropped rather than published wrong.

    ADR 0046 (deficiency D-026) makes the aggregate self-describing and
    overridable. ``include_roles`` names roles that are normally non-physical
    (``_NON_PHYSICAL_ROLES``) but should be counted for this run — an opted-in
    ``fixture`` then flows through the *same* qualifying list, so mass, center of
    mass, and inertia all reflect it consistently. The returned record gains
    ``included_roles`` (sorted distinct roles that contributed) and ``excluded``
    (one ``{label, role}`` per object dropped *by the role filter*, in publication
    order); a part skipped for missing volume/centroid is a data skip, not a role
    exclusion, so it is deliberately absent from ``excluded``.
    """

    # Roles the caller opted back in (ADR 0046): the still-excluded set is the
    # default non-physical set minus anything explicitly requested. A role not in
    # the non-physical set (e.g. "part") is a harmless no-op here.
    opted_in = set(include_roles or ())
    excluded_roles = _NON_PHYSICAL_ROLES - opted_in

    # First pass: collect qualifying parts with their volume, centroid, any
    # positive density, and their (optional) geometric inertia tensor. Track the
    # roles that contributed and the objects the role filter dropped, so the
    # aggregate can describe itself.
    qualifying: list[tuple[float, list[float], float | None, list[list[float]] | None]] = []
    included_role_set: set[str] = set()
    excluded: list[dict[str, Any]] = []
    for obj in objects:
        # Aggregate every physical part. The primary part is idiomatically
        # published as role="final" (the starter design and most assemblies do),
        # so excluding all non-"part" roles would silently drop the heaviest part
        # from the assembly center of mass and skew a stability/load-cell check.
        role = obj.get("role", "part")
        if role in excluded_roles:
            # A role exclusion is a deliberate, reportable drop (D-026).
            excluded.append({"label": obj.get("label"), "role": role})
            continue
        mass_properties = obj.get("mass_properties", {})
        volume = mass_properties.get("volume")
        center = _coerce_point(mass_properties.get("center_of_mass"))
        if not isinstance(volume, (int, float)) or volume <= 0 or center is None:
            # A data skip (no volume/centroid) is NOT a role exclusion, so it is
            # not recorded in ``excluded``.
            continue
        density = obj.get("metadata", {}).get("density")
        density = float(density) if isinstance(density, (int, float)) and density > 0 else None
        inertia = _coerce_matrix(mass_properties.get("matrix_of_inertia"))
        qualifying.append((float(volume), center, density, inertia))
        included_role_set.add(role)

    if not qualifying:
        return None

    # Mass-weight only when EVERY part supplied a positive density. In any mixed
    # or absent-density case, weight purely by volume so the result is a
    # consistent uniform-density centroid rather than a unit-inconsistent hybrid
    # of mass weights and volume weights.
    all_have_density = all(density is not None for _, _, density, _ in qualifying)
    contributions = [
        # ``density is not None`` always holds when all_have_density; it is
        # spelled out so the type checker sees the narrowing.
        (volume * density if all_have_density and density is not None else volume, center)
        for volume, center, density, _ in qualifying
    ]
    total = sum(weight for weight, _ in contributions)
    if total <= 0:
        return None
    center_of_mass = [
        sum(weight * center[axis] for weight, center in contributions) / total
        for axis in range(3)
    ]
    assembly: dict[str, Any] = {
        "center_of_mass": center_of_mass,
        "mass": total,
        "weighting": "mass" if all_have_density else "volume",
        # part_count is the number of INCLUDED contributing parts (ADR 0046 makes
        # this unambiguous alongside included_roles/excluded).
        "part_count": len(contributions),
        # ADR 0046 (D-026): make the aggregate self-describing. included_roles is
        # the sorted distinct roles that actually contributed; excluded lists every
        # object the role filter dropped ({label, role}), so a stability/CoM check
        # can see at a glance what mass it is (and is not) validating.
        "included_roles": sorted(included_role_set),
        "excluded": excluded,
    }

    # ADR 0036: aggregate inertia only when every qualifying part carries a valid
    # 3x3 tensor, so the published tensor is always a complete sum.
    if all(inertia is not None for _, _, _, inertia in qualifying):
        parts = [
            (volume, center, density, inertia)
            for volume, center, density, inertia in qualifying
            if inertia is not None  # always true under the guard; narrows the type
        ]
        # ADR 0037: make the aggregate self-describing. Its units follow the same
        # weighting decision that produced it — a mass moment in g*mm^2 when every
        # part had a density, else a unit-density geometric second moment in mm^5
        # (the inertial analogue of the volume-weighted center of mass).
        assembly["inertia"] = {
            "tensor": _aggregate_inertia(parts, center_of_mass, all_have_density),
            "units": "g*mm^2" if all_have_density else "mm^5",
            "density": "mass-weighted" if all_have_density else "unit (geometric)",
            "about": "assembly center of mass",
            "axes": "world",
        }
    return assembly


def inspect_run(run_dir: Path) -> dict[str, Any]:
    """Write ``spatial.json`` for a run and return a compact summary."""

    diagnostics = read_json(run_dir / "diagnostics.json")
    objects = [_with_bbox_size(dict(obj)) for obj in diagnostics.get("published", [])]
    detected, detection_warnings = _auto_detect_features(diagnostics, run_dir)
    features = _merge_features(list(diagnostics.get("features", [])), detected)
    spatial = {
        "schema_version": "1.0",
        "units": diagnostics.get("units", "mm"),
        "objects": objects,
        "features": features,
    }
    # Ingestion warnings are agent-visible facts about this run, so they live in
    # spatial.json; the key is additive and only present when something failed.
    if detection_warnings:
        spatial["warnings"] = detection_warnings
    # ADR 0046: run-level assembly options (persisted into diagnostics by the
    # worker) let a design opt a normally non-physical role into the aggregate.
    assembly_opts = diagnostics.get("assembly_options") or {}
    include_roles = assembly_opts.get("include_roles")
    assembly = _assembly_center_of_mass(objects, include_roles=include_roles)
    if assembly is not None:
        spatial["assembly"] = assembly
    write_json(run_dir / "spatial.json", spatial)
    return {
        "status": "ok",
        "spatial_path": str(run_dir / "spatial.json"),
        "objects": len(objects),
        "features": len(features),
    }
