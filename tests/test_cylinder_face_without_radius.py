"""Detection measures a cylindrical face that build123d cannot measure.

A boolean can leave a cylinder wrapped in a ``Geom_RectangularTrimmedSurface``.
build123d still reports ``geom_type`` CYLINDER for such a face (it asks OCCT's
surface adaptor, which unwraps the trim), but ``Face.radius`` and
``Face.axis_of_rotation`` return ``None`` for it. Detection read those two
properties and raised ``AttributeError``, failing the whole part. It happens on
a slot cut with a box-plus-two-cylinders cutter (LOG.md, 2026-12-01, item 12).
"""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.kernel
build123d = pytest.importorskip("build123d")

from build123d import Box, Cylinder, GeomType, Location, Pos, SlotOverall, extrude  # noqa: E402

from cadx.inspector import _detected_topology_features  # noqa: E402


def _union_slot_plate():
    """60 x 30 x 4 plate with a 26 x 6 slot cut by a box and two end cylinders."""

    cutter = Box(20, 6, 10) + Pos(-10, 0, 0) * Cylinder(3, 10) + Pos(10, 0, 0) * Cylinder(3, 10)
    return Box(60, 30, 4) - cutter


def _slot_overall_plate():
    """The same plate and slot, cut with ``SlotOverall``."""

    return Box(60, 30, 4) - extrude(SlotOverall(26, 6), amount=10, both=True)


def _non_planar(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [feature for feature in features if feature["kind"] != "planar_datum"]


def _approx_record(record: dict[str, Any]) -> dict[str, Any]:
    """Compare numbers within 1e-9 mm: the two cutters reach the same geometry
    through different booleans."""

    return {
        key: pytest.approx(value, abs=1e-9) if isinstance(value, (float, list)) else value
        for key, value in record.items()
    }


@pytest.mark.parametrize(
    "placement",
    # Slot pairing needs the slot along X, Y, or Z, so the second pose turns
    # the plate a quarter turn and moves it.
    [Location(), Location((5, -3, 2), (0, 0, 90))],
    ids=["as_built", "quarter_turn"],
)
def test_box_and_cylinders_slot_matches_slot_overall(placement):
    part = _union_slot_plate().located(placement)
    # The case this file exists for: one slot-end face that build123d cannot measure.
    assert any(
        face.geom_type == GeomType.CYLINDER and face.radius is None for face in part.faces()
    ), "the box-plus-cylinders cutter no longer leaves a trimmed cylinder face"

    union_slot = _non_planar(_detected_topology_features(part, "p"))
    reference = _non_planar(_detected_topology_features(_slot_overall_plate().located(placement), "p"))

    assert [feature["kind"] for feature in reference] == ["slot"]
    assert union_slot == [_approx_record(record) for record in reference]


class _MislabelledFace:
    """A face that reports CYLINDER although its surface is a plane.

    Real faces cannot do this (``geom_type`` comes from the same OCCT adaptor
    detection reads), so it stands in for any face whose cylinder cannot be
    read: such a face must be skipped, not fail the part.
    """

    geom_type = GeomType.CYLINDER

    def __init__(self, face: Any) -> None:
        self._face = face

    def __getattr__(self, name: str) -> Any:
        return getattr(self._face, name)


class _ShapeWithExtraFace:
    def __init__(self, shape: Any, extra: Any) -> None:
        self._shape = shape
        self._extra = extra

    def faces(self) -> list[Any]:
        return [*self._shape.faces(), self._extra]

    def solids(self) -> Any:
        return self._shape.solids()


def test_cylinder_face_with_no_cylinder_is_skipped():
    plate = Box(40, 40, 10) - Cylinder(3, 10)
    expected = _detected_topology_features(plate, "plate")

    shape = _ShapeWithExtraFace(plate, _MislabelledFace(plate.faces()[0]))
    assert _detected_topology_features(shape, "plate") == expected
