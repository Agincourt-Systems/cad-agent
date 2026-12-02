"""Lightweight sheet-metal bend modeling.

build123d ships no native sheet-metal unfolder, and a general BREP unfolder is
unnecessary for the rectilinear brackets this harness targets. This module
models a part as flat flanges joined by explicit bend operations, computing the
developed (flat) length from the material's bend allowance so a shop like
SendCutSend can cut-and-bend a single part instead of bolting flats together.

One ``bend_chain(...)`` description yields both a folded 3D solid (so the existing
clearance / interference / center-of-mass machinery can reason about the part in
its assembled pose) and a flat pattern carrying the bend lines on a dedicated
layer plus a machine-readable bend table for the press-brake operator.

ADR 0016 shipped the single-bend ``bend(flange_a, flange_b, ...)`` helper. ADR
0032 (deficiency D-003) generalises the geometry to an ordered flange/bend
*chain* — U-channels and clevis brackets with two 90-degree bends cut as ONE flat
blank — and re-expresses ``bend`` as a thin wrapper over ``bend_chain`` so the
single-bend API and all its published behaviour are unchanged.

Coordinate frames (ADR 0042, deficiency D-024). The **flat pattern** is
width-centred: it spans ``x in [0, developed_length]`` and ``y in [-width/2,
+width/2]``. The **folded solid** places the base flange's lower fibre on ``z =
0`` with the developed length along ``+x``, and by default is extruded across its
width to ``y in [-width, 0]`` — to one side of ``y = 0``, *not* centred on it. The
opt-in ``center_width=True`` keyword shifts only the folded solid to the
width-centred ``y in [-width/2, +width/2]`` frame. These conventions are stated so
an assembly author is never surprised by the half-width offset D-024 reported.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from math import atan2, ceil, cos, degrees, floor, isfinite, log10, pi, radians, sin
from numbers import Real
from typing import Any


@dataclass(frozen=True)
class SheetMetalPart:
    """A sheet-metal part: folded solid, flat pattern, and bend table.

    ``folded`` is a build123d ``Part`` suitable for ``publish_sheet_metal``;
    ``flat_profile`` is a build123d ``Sketch`` (the single cut outline, with any
    holes/cutouts subtracted as inner wires); ``bend_lines`` are the build123d
    ``Edge`` objects drawn on the DXF ``bend`` layer (one per bend); ``bends`` is
    the JSON-safe bend table written to ``bends.json`` (one row per bend); and
    ``holes`` is the JSON-safe list of flat-pattern holes/cutouts (ADR 0040) that
    ``publish_sheet_metal`` republishes as ``spatial.json`` features so the DFM
    rules bind. ``holes`` defaults to empty, so a part with no holes is identical
    to a pre-ADR-0040 part.

    ``thickness`` and ``width`` (ADR 0050) record the sheet thickness and blank
    width the part was authored with, so ``publish_sheet_metal`` can serialize a
    self-describing ``sheet`` metadata block (blank extents + thickness) into
    ``spatial.json`` and the DFM rules need no explicit ``thickness`` /
    ``blank_length`` / ``blank_width`` parameters. Both default to ``None`` so a
    hand-built ``SheetMetalPart`` remains valid and simply gets no block.

    ``warnings`` (ADR 0082) lists advisory records for inputs that are valid
    but unusual, currently ``{"type": "k_factor_unusual", "bend", "k_factor",
    "message"}`` for a k-factor above 0.5. ``publish_sheet_metal`` carries
    them to ``diagnostics.json`` ``warnings``. Empty by default.
    """

    developed_length: float
    folded: Any
    flat_profile: Any
    bend_lines: list[Any]
    bends: list[dict[str, Any]]
    holes: list[dict[str, Any]] = field(default_factory=list)
    thickness: float | None = None
    width: float | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)


def _bend_allowance(angle_deg: float, inside_radius: float, k_factor: float, thickness: float) -> float:
    """Length of the neutral fiber stretched around one bend.

    ``BA = (pi/180) * angle * (inside_radius + k_factor * thickness)``. The flat
    blank is longer than the sum of the flange lengths by the sum of the bend
    allowances, which is the whole point of the developed-length calculation.
    """

    return (pi / 180.0) * angle_deg * (inside_radius + k_factor * thickness)


# ADR 0075: the shortest outside-surface arc (mm) the folded model accepts.
# OCCT cannot build the cross-section face at or below 2.7e-7 mm; this keeps a
# margin of about 370x and is far below any fabrication tolerance.
MIN_OUTSIDE_ARC_MM = 1e-4

# ADR 0075: relative shortfall of the folded cross-section's area, against the
# sum of its leg and bend pieces, that means two legs overlap after folding.
# Touching legs (a closed hem) differ by about 1e-10.
_OVERLAP_AREA_TOLERANCE = 1e-6


def _bend_number(index: int, spec: Any, key: str) -> float:
    """Read one required bend value as a finite float, naming the key on failure."""

    if key not in spec:
        raise ValueError(f"bend {index}: missing key {key!r}")
    value = spec[key]
    # bool is an int subclass but is never a size or an angle.
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise ValueError(f"bend {index}: {key!r} must be a finite number, got {value!r}")
    return float(value)


def _validate_bend(index: int, spec: Any, thickness: float) -> tuple[float, float, float, str]:
    """Return ``(angle_deg, inside_radius, k_factor, direction)`` for one bend spec.

    Raises ``ValueError`` naming bend ``index`` for a malformed spec (ADR 0064),
    a ``k_factor`` outside ``[0, 1]`` (ADR 0082), or a bend the folded model
    cannot draw (ADR 0075): an outside-surface arc ``(inside_radius +
    thickness) * radians(angle_deg)`` under ``MIN_OUTSIDE_ARC_MM``. The
    k-factor bound depends on the k-factor alone; the folded solid is drawn at
    the true inside radius, so the k-factor never limits whether it can be
    built.
    """

    if not isinstance(spec, Mapping):
        raise ValueError(f"bend {index}: expected a mapping of bend keys, got {spec!r}")
    direction = spec.get("direction", "up")
    if direction not in ("up", "down"):
        raise ValueError(f"bend {index}: direction must be 'up' or 'down', got {direction!r}")
    angle_deg = _bend_number(index, spec, "angle_deg")
    inside_radius = _bend_number(index, spec, "inside_radius")
    k_factor = _bend_number(index, spec, "k_factor")
    # Past 180 degrees the second leg turns back into the first; whether it
    # collides depends on leg length, and no press brake forms past a hem.
    if not 0.0 < angle_deg <= 180.0:
        raise ValueError(f"bend {index}: angle_deg must satisfy 0 < angle_deg <= 180, got {angle_deg:g}")
    if inside_radius < 0.0:
        raise ValueError(f"bend {index}: inside_radius must be >= 0, got {inside_radius:g}")
    # ADR 0082: outside [0, 1] the neutral axis is outside the material, which
    # means a unit or sign mistake and a flat pattern of the wrong length. With
    # inside_radius >= 0 this also keeps the neutral radius, and so the bend
    # allowance, non-negative (the ADR 0075 rule it replaces).
    if not 0.0 <= k_factor <= 1.0:
        definition = (
            f"bend {index}: k_factor {k_factor:g} is outside 0 <= k_factor <= 1. The k-factor is the "
            "neutral axis position as a fraction of the thickness measured from the inside face, "
            "so 0 is the inside face and 1 the outside face; air bending gives about 0.3 to 0.5"
        )
        if k_factor > 1.0:
            raise ValueError(
                f"{definition}. If {k_factor:g} was meant as a percentage, use k_factor="
                f"{k_factor / 100.0:.4g}; as the neutral-axis offset in mm, use k_factor="
                f"{k_factor / thickness:.4g}"
            )
        raise ValueError(f"{definition}. A negative k-factor puts the neutral axis outside the material on the inside")
    outside_arc = (inside_radius + thickness) * radians(angle_deg)
    if outside_arc < MIN_OUTSIDE_ARC_MM:
        smallest = degrees(MIN_OUTSIDE_ARC_MM / (inside_radius + thickness))
        # Round up to three significant figures so the printed value passes.
        step = 10.0 ** (floor(log10(smallest)) - 2)
        smallest = ceil(smallest / step) * step
        raise ValueError(
            f"bend {index}: angle_deg {angle_deg:g} with inside_radius {inside_radius:g} mm and "
            f"thickness {thickness:g} mm gives an outside arc of {outside_arc:.3g} mm, shorter than "
            f"the {MIN_OUTSIDE_ARC_MM:g} mm the folded solid can be built with; use "
            f"angle_deg >= {smallest:.3g} or a larger inside_radius"
        )
    return angle_deg, inside_radius, k_factor, direction


# ADR 0082: above this k-factor the neutral axis is on the outside half of the
# sheet, which bending theory does not give; the usual cause is a DIN 6935
# correction factor, which is twice this k-factor.
K_FACTOR_ADVISORY_MAX = 0.5


def _k_factor_warning(index: int, k_factor: float) -> dict[str, Any] | None:
    """Return a ``k_factor_unusual`` warning record for bend ``index``, or ``None``."""

    if k_factor <= K_FACTOR_ADVISORY_MAX:
        return None
    return {
        "type": "k_factor_unusual",
        "bend": index,
        "k_factor": k_factor,
        "message": (
            f"bend {index}: k_factor {k_factor:g} is above {K_FACTOR_ADVISORY_MAX:g}, which puts the "
            "neutral axis on the outside half of the sheet; air bending gives about 0.3 to 0.5. "
            f"A DIN 6935 correction factor is twice this k-factor: DIN {k_factor:g} is "
            f"k_factor={k_factor / 2.0:g}"
        ),
    }


class _FoldOverlapError(Exception):
    """Two legs of a folded chain overlap (ADR 0075 decision 7)."""


def _folded_profile(
    flanges: list[float],
    angles_deg: list[float],
    directions: list[str],
    radii: list[float],
    *,
    thickness: float,
    width: float,
    holes: list[dict[str, Any]] | None = None,
    center_width: bool = False,
) -> Any:
    """Connected folded solid at the true inside radius (ADR 0034, ADR 0075).

    The cross-section in the XZ plane is the union of one rectangle per leg,
    ``thickness`` thick and as long as the leg, and one annular sector per bend,
    with inside radius ``radii[j]`` and outside radius ``radii[j] + thickness``
    (a circular sector when the inside radius is 0). It is extruded by
    ``width``. A walk along the mid-surface places the pieces: each leg runs
    straight along the current heading, and each bend turns it by the bend
    angle on an arc of mid-surface radius ``radii[j] + thickness / 2``, left for
    ``up`` and right for ``down``. The k-factor plays no part: it sets only the
    flat pattern's bend allowance.

    Volume is ``thickness * width * (sum(flanges) + sum(radians(angle_j) *
    (radii[j] + thickness / 2)))`` before holes, which differs from the blank
    volume by ``(0.5 - k_factor) * thickness`` per radian of bend per unit of
    ``thickness * width``.

    Raises ``_FoldOverlapError`` when the union's area falls short of the sum of
    the pieces, which means two legs overlap after folding; the union itself
    would fuse them into a valid solid with the wrong volume.
    """

    from build123d import BuildLine, BuildSketch, CenterArc, Line, Plane, Polygon, extrude, make_face

    # Walk the mid-surface in a 2D (u == x, v == z) frame. The base flange runs
    # along +x with its lower face on z = 0 (mid-surface at z = t/2).
    #
    # ADR 0040: record each flange's mid-surface start point and heading so a
    # flange-local hole (flange index + along/across offsets) lands at its
    # stated distance from the start of its straight leg.
    half = thickness / 2.0
    px, pz = 0.0, half  # current mid-surface point
    phi = 0.0  # heading angle, CCW from +x toward +z
    flange_frames: list[tuple[float, float, float]] = []
    expected_area = 0.0
    count = len(flanges)
    with BuildSketch(Plane.XZ) as sketch:
        for index, length in enumerate(flanges):
            flange_frames.append((px, pz, phi))
            heading = (cos(phi), sin(phi))
            left = (-sin(phi) * half, cos(phi) * half)  # half-thickness offset to the left
            end = (px + heading[0] * length, pz + heading[1] * length)
            if length > 0.0:  # a zero-length leg adds no material
                Polygon(
                    (px + left[0], pz + left[1]),
                    (end[0] + left[0], end[1] + left[1]),
                    (end[0] - left[0], end[1] - left[1]),
                    (px - left[0], pz - left[1]),
                    align=None,
                )
                expected_area += thickness * length
            px, pz = end
            if index >= count - 1:
                continue
            inside, mid = radii[index], radii[index] + half
            outside = inside + thickness
            if directions[index] == "up":
                # Left turn: centre 90 deg CCW of the heading; signed sweep +angle.
                normal = (-sin(phi), cos(phi))
                sweep = angles_deg[index]
            else:
                normal = (sin(phi), -cos(phi))
                sweep = -angles_deg[index]
            center = (px + mid * normal[0], pz + mid * normal[1])
            start_angle = degrees(atan2(pz - center[1], px - center[0]))
            start, stop = radians(start_angle), radians(start_angle + sweep)

            def at(radius: float, angle: float, center: tuple[float, float] = center) -> tuple[float, float]:
                return (center[0] + radius * cos(angle), center[1] + radius * sin(angle))

            with BuildLine():
                CenterArc(center, outside, start_angle, sweep)
                if inside > 0.0:
                    Line(at(outside, stop), at(inside, stop))
                    CenterArc(center, inside, start_angle + sweep, -sweep)
                    Line(at(inside, start), at(outside, start))
                else:  # sharp inside corner: a circular sector
                    Line(at(outside, stop), center)
                    Line(center, at(outside, start))
            make_face()
            expected_area += radians(angles_deg[index]) * thickness * mid
            px, pz = at(mid, stop)
            phi += radians(sweep)

    area = sketch.sketch.area
    if area < expected_area * (1.0 - _OVERLAP_AREA_TOLERANCE):
        raise _FoldOverlapError(
            f"two legs overlap after folding (cross-section area {area:.6g} mm^2, "
            f"{expected_area:.6g} mm^2 without overlap)"
        )
    solid = extrude(sketch.sketch, width)

    # ADR 0040: subtract each flange-local hole/cutout from the folded solid so
    # mass / volume / render agree with the fabricated blank. The extrude runs
    # along -y (Plane.XZ normal), so the folded strip spans y in [-width, 0]; the
    # width centreline (v = 0) therefore maps to y = -width/2. Each hole sits on
    # its flange's mid-surface at the recorded start point advanced ``u`` along the
    # heading, and pierces along the flange surface normal (-sin phi, 0, cos phi).
    # Because the hole lies wholly within the flat flange (bend-crossing is
    # rejected in ``bend_chain``), a cylinder/box of depth 3*t removes exactly the
    # prism ``area * t`` — the basis of ADR 0040's volume identity.
    for hole in holes or []:
        solid = _subtract_hole(solid, hole, flange_frames, thickness=thickness, width=width)

    # ADR 0042 (D-024): by default the folded solid spans y in [-width, 0] (the
    # Plane.XZ extrude normal is -y). center_width shifts it by +width/2 so it
    # spans the width-centred y in [-width/2, +width/2], aligned with the flat
    # pattern. A rigid translation: volume and every other extent are unchanged,
    # and holes (already cut above) move with the solid.
    if center_width:
        solid = solid.translate((0.0, width / 2.0, 0.0))
    return solid


def _subtract_hole(
    solid: Any,
    hole: dict[str, Any],
    flange_frames: list[tuple[float, float, float]],
    *,
    thickness: float,
    width: float,
) -> Any:
    """Cut one flat-pattern hole out of the folded solid at its flange's 3-D pose.

    ``hole`` carries its flange index and in-flange ``u`` (along the flange from
    the leading edge) / ``v`` (across the width from the centreline) offsets, plus
    the primitive (a round hole with ``diameter`` or a rectangular cutout with
    ``length``/``width``). The cutter is oriented by the flange's heading so it
    pierces perpendicular to the flange face.
    """

    from build123d import Box, Cylinder, Plane

    sx, sz, phi = flange_frames[hole["flange"]]
    heading = (cos(phi), 0.0, sin(phi))
    normal = (-sin(phi), 0.0, cos(phi))
    origin = (sx + hole["u"] * cos(phi), hole["v"] - width / 2.0, sz + hole["u"] * sin(phi))
    plane = Plane(origin=origin, x_dir=heading, z_dir=normal)
    depth = thickness * 3.0  # over-length so the cutter fully clears both faces
    if hole["kind"] == "cylindrical_hole":
        cutter = plane * Cylinder(radius=hole["diameter"] / 2.0, height=depth)
    else:  # rectangular cutout: length along the flange (u), width across (v)
        cutter = plane * Box(hole["length"], hole["width"], depth)
    return solid - cutter


def _resolve_holes(
    holes: list[dict[str, Any]] | None,
    flanges: list[float],
    flange_starts: list[float],
    bend_regions: list[tuple[float, float]],
    *,
    developed_length: float,
    width: float,
) -> list[dict[str, Any]]:
    """Validate and unfold flange-local holes into developed-blank coordinates.

    ADR 0040. Each ``hole`` is ``{"flange": j, "u": <along>, "v": <across>, ...}``
    where ``u`` runs from flange ``j``'s leading edge (its smaller developed x) and
    ``v`` from the width centreline. A round hole carries ``diameter``; a
    rectangular cutout carries ``length`` (along ``u``) and ``width`` (across
    ``v``). The developed centre is ``[flange_starts[j] + u, v, 0]``.

    Two hard guards keep the flat and folded geometry in agreement. A hole whose
    developed extent overlaps any bend-allowance region would wrap the radius when
    folded (its removed volume would not be a clean prism), and a hole running off
    the outline would not lie on the blank — both raise a clear ``ValueError``
    rather than silently producing a wrong part.
    """

    eps = 1e-9
    resolved: list[dict[str, Any]] = []
    for order, hole in enumerate(holes or []):
        flange = hole.get("flange")
        if not isinstance(flange, int) or not 0 <= flange < len(flanges):
            raise ValueError(f"hole {order}: 'flange' must be an index in [0, {len(flanges) - 1}], got {flange!r}")
        try:
            u = float(hole["u"])
            v = float(hole["v"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"hole {order}: needs numeric 'u' and 'v' offsets ({exc})") from exc

        has_diameter = hole.get("diameter") is not None
        has_rect = hole.get("length") is not None and hole.get("width") is not None
        if has_diameter == has_rect:
            raise ValueError(
                f"hole {order}: specify exactly one of 'diameter' (round) or "
                "'length'+'width' (rectangular cutout)"
            )
        if has_diameter:
            diameter = float(hole["diameter"])
            if diameter <= 0:
                raise ValueError(f"hole {order}: diameter must be positive")
            half_u = half_v = diameter / 2.0
            record: dict[str, Any] = {"kind": "cylindrical_hole", "diameter": diameter}
        else:
            length = float(hole["length"])
            hwidth = float(hole["width"])
            if length <= 0 or hwidth <= 0:
                raise ValueError(f"hole {order}: cutout length and width must be positive")
            half_u, half_v = length / 2.0, hwidth / 2.0
            record = {"kind": "cutout", "length": length, "width": hwidth}

        cx = flange_starts[flange] + u
        cy = v
        # Reject a hole that straddles a bend line: its developed x-extent must not
        # overlap any bend-allowance region.
        for j, (r_start, r_end) in enumerate(bend_regions):
            if cx - half_u < r_end - eps and cx + half_u > r_start + eps:
                raise ValueError(
                    f"hole {order} on flange {flange} crosses bend line {j} "
                    f"(developed x-extent [{cx - half_u:.3f}, {cx + half_u:.3f}] overlaps bend "
                    f"region [{r_start:.3f}, {r_end:.3f}]); a hole must lie within one flat flange"
                )
        # Reject a hole that runs off the blank outline (free edge or width).
        if cx - half_u < -eps or cx + half_u > developed_length + eps:
            raise ValueError(
                f"hole {order} on flange {flange} runs off the blank length "
                f"(developed x-extent [{cx - half_u:.3f}, {cx + half_u:.3f}] outside "
                f"[0, {developed_length:.3f}])"
            )
        if cy - half_v < -width / 2.0 - eps or cy + half_v > width / 2.0 + eps:
            raise ValueError(
                f"hole {order} on flange {flange} runs off the blank width "
                f"(across-width extent [{cy - half_v:.3f}, {cy + half_v:.3f}] outside "
                f"[{-width / 2.0:.3f}, {width / 2.0:.3f}])"
            )

        record.update({"flange": flange, "u": u, "v": v, "center": [cx, cy, 0.0]})
        resolved.append(record)
    return resolved


def bend_chain(
    flanges: list[float],
    bends: list[dict[str, Any]],
    *,
    thickness: float,
    width: float,
    holes: list[dict[str, Any]] | None = None,
    center_width: bool = False,
) -> SheetMetalPart:
    """Model an ordered flange/bend chain as ONE flat blank + folded solid.

    ``flanges`` is an ordered list of ``N`` straight-leg lengths (mm): the flat
    run of each leg, excluding the bend arcs. Each folded leg keeps that length
    and the bend is added at the corner with its true inside radius (ADR 0075),
    so a single 90 degree bend folds to the bounding box
    ``(flanges[0] + inside_radius + t, width, flanges[1] + inside_radius + t)``.
    The k-factor sets only the bend allowance of the flat pattern. ``bends`` is a list of ``N-1``
    bend descriptions, each a dict with keys ``angle_deg`` (``0 < angle_deg <=
    180``), ``inside_radius`` (mm, ``>= 0``), ``k_factor`` (``0 <= k_factor <=
    1``, the neutral axis as a fraction of ``t`` from the inside face), and
    optional ``direction`` (``"up"``, the default, or ``"down"``). A k-factor
    above 0.5 is accepted with a ``k_factor_unusual`` record in the returned
    part's ``warnings`` (ADR 0082).

    Raises ``ValueError`` naming the bend index for a missing or non-numeric key,
    an angle out of range, a negative inside radius (ADR 0064), a k-factor
    outside ``[0, 1]`` (ADR 0082), or an outside arc
    ``(inside_radius + t) * radians(angle_deg)`` under ``MIN_OUTSIDE_ARC_MM``;
    the last message gives the smallest angle that works (ADR 0075). Also
    raises ``ValueError`` rather than return a folded solid whose legs overlap
    after folding or that the kernel reports invalid.

    The developed length is ``sum(flanges) + sum(BA_j)``: the single blank is
    longer than the sum of the flange lengths by the sum of the bend allowances,
    so the shared web of a U-channel is counted exactly once (never the per-pair
    double-count the deficiency flags). Bend ``j`` sits at developed position
    ``sum(flanges[0..j]) + sum(BA[0..j-1]) + BA_j/2`` — the centreline of its bend
    region — and spans the full width. The folded solid is a single connected
    solid (:func:`_folded_profile`); its volume is not the blank volume, because
    the bends are drawn at the true radius while the legs keep their length.

    **Folded-solid frame (ADR 0042, D-024).** The base flange's lower fibre lies
    on ``z = 0`` and the developed length runs along ``+x``. By default the part
    is extruded across its width to **``y in [-width, 0]``** — i.e. to one side of
    the ``y = 0`` plane, *not* centred on it. (The flat pattern, by contrast, is
    width-centred on ``y in [-width/2, +width/2]``.) Passing ``center_width=True``
    translates only the folded solid by ``+width/2`` in ``y`` so it spans the
    width-centred ``y in [-width/2, +width/2]``, aligned with the flat pattern;
    this is a rigid translation that leaves volume, the flat pattern, the bend
    lines, ``bends.json``, and every spatial feature unchanged. The default is
    ``False`` because downstream consumers depend on the historical frame.

    ``holes`` (ADR 0040, D-019) is an optional list of hole/cutout primitives in
    **flange-local** frames — ``{"flange": j, "u": <along>, "v": <across>,
    "diameter": d}`` for a round hole, or ``length``/``width`` in place of
    ``diameter`` for a rectangular cutout. Each is unfolded into the developed
    blank (subtracted from the flat DXF outline as an inner wire) and subtracted
    from the folded solid at its flange's 3-D pose, so the cut file, the DFM
    features, and the mass/volume all carry the same holes. A hole that would
    straddle a bend line, or run off the blank, raises a clear ``ValueError``.
    """

    if width <= 0 or thickness <= 0:
        raise ValueError("sheet-metal width and thickness must be positive")
    if len(flanges) < 2:
        raise ValueError("a bend chain needs at least two flanges")
    if len(bends) != len(flanges) - 1:
        raise ValueError(
            f"a chain of {len(flanges)} flanges needs {len(flanges) - 1} bends, got {len(bends)}"
        )
    if any(length < 0 for length in flanges):
        raise ValueError("flange lengths must be non-negative")

    angles_deg: list[float] = []
    directions: list[str] = []
    radii: list[float] = []
    allowances: list[float] = []
    advisories: list[dict[str, Any]] = []
    for index, spec in enumerate(bends):
        angle_deg, inside_radius, k_factor, direction = _validate_bend(index, spec, thickness)
        advisory = _k_factor_warning(index, k_factor)
        if advisory is not None:
            advisories.append(advisory)
        angles_deg.append(angle_deg)
        directions.append(direction)
        radii.append(inside_radius)
        allowances.append(_bend_allowance(angle_deg, inside_radius, k_factor, thickness))

    developed_length = sum(flanges) + sum(allowances)

    # Developed span of each flange and each bend region, shared by the flat
    # unfold (holes), the bend lines, and the folded-solid hole subtraction so all
    # three cannot drift. Flange j starts at sum(flanges[0..j-1]) + sum(BA[0..j-1]);
    # bend region j fills the BA gap between flange j and flange j+1.
    flange_starts: list[float] = []
    bend_regions: list[tuple[float, float]] = []
    cursor = 0.0
    for index, length in enumerate(flanges):
        flange_starts.append(cursor)
        cursor += length
        if index < len(allowances):
            bend_regions.append((cursor, cursor + allowances[index]))
            cursor += allowances[index]

    resolved_holes = _resolve_holes(
        holes, flanges, flange_starts, bend_regions, developed_length=developed_length, width=width
    )

    from build123d import Circle, Line, Pos, Rectangle

    # A single (developed_length x width) blank with x running 0..developed_length.
    # With no holes this is exactly the pre-ADR-0040 profile; holes are subtracted
    # as inner wires (algebra-mode ``-=``) so ExportDXF emits them on the cut layer
    # with the outline.
    flat_profile: Any = Pos(developed_length / 2.0, 0) * Rectangle(developed_length, width)
    for hole in resolved_holes:
        cx, cy = hole["center"][0], hole["center"][1]
        if hole["kind"] == "cylindrical_hole":
            flat_profile -= Pos(cx, cy) * Circle(hole["diameter"] / 2.0)
        else:
            flat_profile -= Pos(cx, cy) * Rectangle(hole["length"], hole["width"])

    # Place one bend line per bend at the centreline of its bend region measured
    # along the developed axis: cumulative flange lengths up to and including this
    # bend's leading flange, plus every earlier bend allowance, plus half this
    # bend's own allowance.
    bend_lines: list[Any] = []
    bend_rows: list[dict[str, Any]] = []
    cumulative_flanges = 0.0
    cumulative_ba = 0.0
    for index, spec in enumerate(bends):
        cumulative_flanges += flanges[index]  # flange leading into this bend
        bend_x = cumulative_flanges + cumulative_ba + allowances[index] / 2.0
        cumulative_ba += allowances[index]

        bend_lines.append(Line((bend_x, -width / 2.0), (bend_x, width / 2.0)))
        bend_rows.append(
            {
                "line": [[bend_x, -width / 2.0], [bend_x, width / 2.0]],
                "angle": float(angles_deg[index]),
                "direction": directions[index],
                "inside_radius": float(spec["inside_radius"]),
            }
        )

    # ADR 0064 backstop: the per-bend rules cannot see chain-level defects
    # (legs that cross after folding, ADR 0075), so never return a solid whose
    # legs overlap or that the kernel rejected or reports invalid.
    invalid_reason = "the kernel reports is_valid False"
    try:
        folded = _folded_profile(
            flanges,
            angles_deg,
            directions,
            radii,
            thickness=thickness,
            width=width,
            holes=resolved_holes,
            center_width=center_width,
        )
    except _FoldOverlapError as exc:
        folded = None
        invalid_reason = str(exc)
    except Exception as exc:  # OCCT raises its own exception types, not ValueError
        folded = None
        invalid_reason = f"the kernel failed: {type(exc).__name__}: {exc}"
    if folded is None or not folded.is_valid:
        raise ValueError(
            f"the folded solid for flanges {list(flanges)} is not a valid solid ({invalid_reason}); "
            "check for legs that cross each other after folding"
        )

    return SheetMetalPart(
        developed_length=developed_length,
        folded=folded,
        flat_profile=flat_profile,
        bend_lines=bend_lines,
        bends=bend_rows,
        holes=resolved_holes,
        thickness=thickness,
        width=width,
        warnings=advisories,
    )


def bend(
    flange_a: float,
    flange_b: float,
    *,
    angle_deg: float,
    inside_radius: float,
    k_factor: float,
    thickness: float,
    width: float,
    direction: str = "up",
    holes: list[dict[str, Any]] | None = None,
    center_width: bool = False,
) -> SheetMetalPart:
    """Model a two-flange (one-bend) sheet-metal strip.

    ``flange_a``/``flange_b`` are the straight-leg lengths in mm (see
    :func:`bend_chain` for the folded bounding box and the errors), ``width`` is
    the part width across the bend, and the remaining keywords are the bend
    parameters. ``direction`` is ``"up"`` or ``"down"`` and sets the fold sense of
    the folded solid and the bend-table note.

    This is a thin convenience over :func:`bend_chain` (ADR 0032): a two-flange,
    single-bend chain. The developed length is ``flange_a + BA + flange_b`` and the
    single bend line sits at ``flange_a + BA/2`` (the bend-region centerline).
    ``holes`` (ADR 0040) is passed straight through: flange 0 is ``flange_a`` and
    flange 1 is ``flange_b``. ``center_width`` (ADR 0042) controls the folded
    solid's width frame — see :func:`bend_chain`; the default ``False`` keeps the
    historical ``y in [-width, 0]`` frame.
    """

    if flange_a < 0 or flange_b < 0:
        raise ValueError("flange lengths must be non-negative")

    return bend_chain(
        [flange_a, flange_b],
        [
            {
                "angle_deg": angle_deg,
                "inside_radius": inside_radius,
                "k_factor": k_factor,
                "direction": direction,
            }
        ],
        thickness=thickness,
        width=width,
        holes=holes,
        center_width=center_width,
    )
