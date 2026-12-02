"""A zero-radius bend must not be detected as a phantom slot.

ADR 0075 draws a bend at its true inside radius, so ``inside_radius: 0`` now
builds: the corner has an outside arc of radius ``thickness`` and no inside
arc. The bend-arc suppression (D-023) recognised a bend by its concentric
inside/outside pair, so the lone outside arcs of two sharp bends paired up as
the ends of an obround "slot" (found at the ADR 0075 merge).
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.kernel
build123d = pytest.importorskip("build123d")

from build123d import BuildPart, BuildSketch, Locations, Plane, SlotOverall, extrude  # noqa: E402

from cadx.inspector import _detected_topology_features  # noqa: E402
from cadx.sheetmetal import bend_chain  # noqa: E402


def _bend(radius: float, direction: str = "up") -> dict:
    return {"angle_deg": 90, "inside_radius": radius, "k_factor": 0.4, "direction": direction}


def _kinds(shape, radii: list[float]) -> list[str]:
    features = _detected_topology_features(shape, "p", radii)
    return sorted(feature["kind"] for feature in features if feature["kind"] != "planar_datum")


@pytest.mark.parametrize(
    ("flanges", "bends"),
    [
        ([30, 40, 30], [_bend(0), _bend(0)]),
        ([15, 20, 30, 20, 15], [_bend(0, "down"), _bend(0), _bend(0), _bend(0, "down")]),
        ([30, 40, 30], [_bend(0), _bend(1.5)]),
    ],
    ids=["u-channel", "hat-channel", "mixed-radii"],
)
def test_sharp_bends_are_not_slots(flanges, bends):
    part = bend_chain(flanges, bends, thickness=2.0, width=30.0)

    assert _kinds(part.folded, [bend["inside_radius"] for bend in bends]) == []


def test_real_slot_on_a_sharp_bent_part_is_still_detected():
    part = bend_chain([30, 40, 30], [_bend(0), _bend(0)], thickness=2.0, width=30.0)
    # An obround slot, 6 wide and 22 long overall, through the base
    # flange (x 0..30, z 0..2).
    with BuildPart() as cutter:
        with BuildSketch(Plane.XY.offset(-4)):
            with Locations((15, -15)):
                SlotOverall(22, 6)
        extrude(amount=10)
    slotted = part.folded - cutter.part

    features = _detected_topology_features(slotted, "p", [0.0, 0.0])
    slots = [feature for feature in features if feature["kind"] == "slot"]

    assert len(slots) == 1
    assert slots[0]["width"] == pytest.approx(6.0, abs=1e-6)
    assert slots[0]["length"] == pytest.approx(22.0, abs=1e-6)  # overall, end to end
