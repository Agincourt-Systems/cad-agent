"""ADR 0073: a full conical face is detected as a ``conical_hole`` or a
``conical_boss`` with its diameters, included angle, and axial extent.

Before ADR 0073 only planar and cylindrical faces produced features, so a
countersink, a chamfered bore, or a tapered boss was invisible in
``spatial.json`` and a countersunk hole looked like a plain one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from math import atan, degrees
from pathlib import Path

import pytest

pytestmark = pytest.mark.kernel
pytest.importorskip("build123d")

from build123d import (  # noqa: E402
    Align,
    Axis,
    Box,
    BuildPart,
    Cone,
    CounterSinkHole,
    Cylinder,
    GeomType,
    GridLocations,
    Location,
    Locations,
    Pos,
    chamfer,
)

from cadx.inspector import _detected_topology_features  # noqa: E402

_CONICAL = {"conical_hole", "conical_boss"}

# The placements of tests/test_tilted_feature_detection.py: about X, about Y,
# and a compound rotation with a translation.
_PLACEMENTS = [
    pytest.param(Location((0, 0, 0), (30, 0, 0)), id="tilt-x-30"),
    pytest.param(Location((0, 0, 0), (0, 45, 0)), id="tilt-y-45"),
    pytest.param(Location((12, -7, 3), (20, 35, 50)), id="compound"),
]


def _countersunk_plate(angle: float = 90.0):
    """40 x 40 x 10 plate (z from -5 to 5) with one 6 mm through hole
    countersunk to 12 mm at the top face."""

    with BuildPart() as plate:
        Box(40, 40, 10)
        with Locations((0, 0, 5)):
            CounterSinkHole(radius=3, counter_sink_radius=6, counter_sink_angle=angle)
    return plate.part


def _chamfered_boss():
    """A 10 mm boss standing 10 mm on a plate, its top edge chamfered 1 mm."""

    part = Box(40, 40, 10) + Pos(0, 0, 10) * Cylinder(radius=5, height=10)
    top_edge = part.edges().filter_by(GeomType.CIRCLE).sort_by(Axis.Z)[-1]
    return chamfer(top_edge, length=1)


def _conical(features):
    return [feature for feature in features if feature["kind"] in _CONICAL]


def _of_kind(features, kind):
    return [feature for feature in features if feature["kind"] == kind]


def test_countersunk_through_hole_gives_a_bore_and_a_conical_hole():
    features = _detected_topology_features(_countersunk_plate(), "plate")

    [bore] = _of_kind(features, "cylindrical_hole")
    [sink] = _of_kind(features, "conical_hole")
    assert bore["diameter"] == pytest.approx(6.0, abs=1e-6)
    assert bore["through"] is True
    assert sink["id"] == "feat.auto_plate_conical_hole_1"
    assert sink["diameter_major"] == pytest.approx(12.0, abs=1e-6)
    assert sink["diameter_minor"] == pytest.approx(6.0, abs=1e-6)
    assert sink["included_angle_deg"] == pytest.approx(90.0, abs=1e-6)
    assert sink["depth"] == pytest.approx(3.0, abs=1e-6)
    assert "height" not in sink
    assert sink["convex"] is False
    assert sink["detected"] is True
    assert sink["source_object"] == "obj.plate"
    # Mid-extent on the axis, and the axis points from the narrow end out of
    # the top face.
    assert sink["center"] == pytest.approx([0.0, 0.0, 3.5], abs=1e-6)
    assert sink["axis"] == pytest.approx([0.0, 0.0, 1.0], abs=1e-9)
    assert sink["countersink_of"] == bore["id"]
    # A cone has no single diameter and passes through nothing.
    assert "diameter" not in sink
    assert "through" not in sink


def test_82_degree_countersink_reads_82():
    [sink] = _conical(_detected_topology_features(_countersunk_plate(82.0), "plate"))

    assert sink["kind"] == "conical_hole"
    assert sink["included_angle_deg"] == pytest.approx(82.0, abs=1e-6)
    assert sink["depth"] == pytest.approx(3.0 / 0.8692867378162267, abs=1e-6)  # 3 / tan(41 deg)


def test_chamfered_boss_gives_a_conical_boss():
    features = _detected_topology_features(_chamfered_boss(), "boss")

    [taper] = _conical(features)
    assert taper["kind"] == "conical_boss"
    assert taper["convex"] is True
    assert taper["diameter_major"] == pytest.approx(10.0, abs=1e-6)
    assert taper["diameter_minor"] == pytest.approx(8.0, abs=1e-6)
    assert taper["included_angle_deg"] == pytest.approx(90.0, abs=1e-6)
    assert taper["height"] == pytest.approx(1.0, abs=1e-6)
    assert "depth" not in taper
    assert taper["center"] == pytest.approx([0.0, 0.0, 14.5], abs=1e-6)
    assert taper["axis"] == pytest.approx([0.0, 0.0, -1.0], abs=1e-9)  # narrow top toward wide base
    assert "countersink_of" not in taper  # only a conical hole can countersink a bore
    assert len(_of_kind(features, "cylindrical_boss")) == 1


def test_cone_that_reaches_its_apex_has_minor_diameter_zero():
    [cone] = _conical(_detected_topology_features(Cone(bottom_radius=5, top_radius=0, height=10), "cone"))

    assert cone["kind"] == "conical_boss"
    assert cone["diameter_minor"] == 0.0
    assert cone["diameter_major"] == pytest.approx(10.0, abs=1e-6)
    assert cone["height"] == pytest.approx(10.0, abs=1e-6)
    assert cone["included_angle_deg"] == pytest.approx(2 * degrees(atan(0.5)), abs=1e-6)


def test_partial_cone_is_ignored():
    half = Cone(bottom_radius=5, top_radius=0, height=10) & Box(10, 10, 10, align=(Align.MIN, Align.CENTER, Align.CENTER))

    assert [face for face in half.faces() if face.geom_type == GeomType.CONE]  # the face exists
    assert _conical(_detected_topology_features(half, "half")) == []


def test_bore_wider_than_the_narrow_end_is_not_countersunk():
    """The cone's narrow end must match the bore's diameter, not just its axis."""

    with BuildPart() as plate:
        Box(40, 40, 10)
        with Locations((0, 0, 5)):
            CounterSinkHole(radius=3, counter_sink_radius=6, counter_sink_angle=90)
    part = plate.part - Cylinder(radius=3.5, height=4)  # widens the bore's middle into a cavity

    [sink] = _of_kind(_detected_topology_features(part, "plate"), "conical_hole")

    assert "countersink_of" not in sink


def test_cone_away_from_the_bore_end_is_not_countersunk():
    """A coaxial bore of the narrow end's diameter that the cone does not touch."""

    part = Box(40, 40, 30) - Pos(0, 0, -9) * Cylinder(radius=3, height=12)  # blind bore from the bottom
    part -= Pos(0, 0, 13.5) * Cone(bottom_radius=3, top_radius=6, height=3)  # sink in the top face

    features = _detected_topology_features(part, "plate")
    [sink] = _of_kind(features, "conical_hole")
    [bore] = _of_kind(features, "cylindrical_hole")

    assert sink["diameter_minor"] == pytest.approx(bore["diameter"], abs=1e-6)
    assert "countersink_of" not in sink


def test_offset_bore_of_the_same_diameter_is_not_countersunk():
    """Parallel axes that are not one line do not make a countersink."""

    part = Box(40, 40, 10) - Pos(0, 0, 3.5) * Cone(bottom_radius=3, top_radius=6, height=3)  # sink, no bore
    part -= Pos(12, 0, 0) * Cylinder(radius=3, height=10)  # through bore of the narrow diameter, 12 mm over

    features = _detected_topology_features(part, "plate")
    [sink] = _of_kind(features, "conical_hole")
    [bore] = _of_kind(features, "cylindrical_hole")

    assert sink["diameter_minor"] == pytest.approx(bore["diameter"], abs=1e-6)
    assert "countersink_of" not in sink


def _summary(features):
    """Pose-independent description of the non-planar features."""

    rows = []
    for feature in features:
        if feature["kind"] in _CONICAL:
            rows.append(
                (
                    feature["kind"],
                    round(feature["diameter_major"], 4),
                    round(feature["diameter_minor"], 4),
                    round(feature["included_angle_deg"], 4),
                    round(feature.get("depth", feature.get("height", -1.0)), 4),
                    feature.get("countersink_of"),
                )
            )
        elif feature["kind"] != "planar_datum":
            rows.append((feature["kind"], round(feature["diameter"], 4), feature["through"]))
    return sorted(rows, key=repr)


@pytest.mark.parametrize("placement", _PLACEMENTS)
@pytest.mark.parametrize("build", [_countersunk_plate, _chamfered_boss], ids=["countersink", "chamfered-boss"])
def test_tilted_placement_gives_the_same_summary(build, placement):
    part = build()
    reference = _detected_topology_features(part, "p")
    tilted = _detected_topology_features(part.located(placement), "p")

    assert _summary(tilted) == _summary(reference)
    assert _conical(reference)

    # The axis keeps its sense: the placement's rotation of the unplaced axis.
    [flat], [placed] = _conical(reference), _conical(tilted)
    tip = placement * Location(tuple(flat["axis"]))
    expected = [a - b for a, b in zip(tip.position, placement.position, strict=True)]
    assert placed["axis"] == pytest.approx(expected, abs=1e-6)


def test_part_without_a_cone_keeps_its_records_and_ids():
    block = Box(40, 40, 20)
    block -= Pos(-10, 0, 5) * Cylinder(radius=4, height=10)
    block += Pos(10, 0, 12.5) * Cylinder(radius=5, height=5)

    features = _detected_topology_features(block, "block")

    assert [feature["id"] for feature in features] == [
        *(f"feat.auto_block_planar_datum_{n}" for n in range(1, 7)),
        "feat.auto_block_cylindrical_hole_1",
        "feat.auto_block_cylindrical_boss_1",
        "feat.auto_block_planar_datum_7",
        "feat.auto_block_planar_datum_8",
    ]
    cylinder_keys = {"id", "kind", "source_object", "center", "axis", "diameter", "convex", "through", "detected"}
    [hole] = _of_kind(features, "cylindrical_hole")
    [boss] = _of_kind(features, "cylindrical_boss")
    assert set(hole) == cylinder_keys | {"depth"}
    assert set(boss) == cylinder_keys | {"height"}


def test_cones_do_not_renumber_other_kinds():
    """Ids count per kind, so adding countersinks leaves the bores numbered 1..n."""

    with BuildPart() as plate:
        Box(80, 40, 10)
        with Locations((0, 0, 5)):
            with GridLocations(30, 0, 3, 1):
                CounterSinkHole(radius=3, counter_sink_radius=6, counter_sink_angle=90)
    features = _detected_topology_features(plate.part, "plate")

    bores = _of_kind(features, "cylindrical_hole")
    sinks = _of_kind(features, "conical_hole")
    assert sorted(feature["id"] for feature in bores) == [f"feat.auto_plate_cylindrical_hole_{n}" for n in (1, 2, 3)]
    assert sorted(feature["id"] for feature in sinks) == [f"feat.auto_plate_conical_hole_{n}" for n in (1, 2, 3)]
    # Each sink names the bore on its own axis.
    by_id = {feature["id"]: feature for feature in bores}
    for sink in sinks:
        bore = by_id[sink["countersink_of"]]
        assert bore["center"][:2] == pytest.approx(sink["center"][:2], abs=1e-6)


_DESIGN = """\
from build123d import *
from cadx import publish, publish_feature


def build(params):
    with BuildPart() as plate:
        Box(40, 40, 10)
        with Locations((0, 0, 5)):
            CounterSinkHole(radius=3, counter_sink_radius=6, counter_sink_angle=90)
    publish("plate", plate.part, role="final")
    publish_feature("bolt_hole", kind="cylindrical_hole", diameter=6, center=[0, 0, 0])
    return plate.part
"""


def _run_cadx(cwd: Path, *args: str) -> dict:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_run_reports_the_countersink_against_the_published_bore(tmp_path):
    """Detection and merge together: the bore is absorbed by its publication,
    so the countersink names the publication, and the BOM counts one hole."""

    (tmp_path / "design.py").write_text(_DESIGN, encoding="utf-8")
    payload = _run_cadx(tmp_path, "run", "design.py")
    run_dir = tmp_path / payload["artifact_dir"]
    spatial = json.loads((run_dir / "spatial.json").read_text(encoding="utf-8"))
    ids = {feature["id"] for feature in spatial["features"]}

    [sink] = _of_kind(spatial["features"], "conical_hole")
    assert sink["countersink_of"] == "feat.bolt_hole"
    assert sink["countersink_of"] in ids
    assert not [feature for feature in spatial["features"] if feature["kind"] == "cylindrical_hole" and feature.get("detected")]

    _run_cadx(tmp_path, "bom", str(run_dir))
    [row] = json.loads((run_dir / "bom.json").read_text(encoding="utf-8"))["rows"]
    assert row["hole_count"] == 1
