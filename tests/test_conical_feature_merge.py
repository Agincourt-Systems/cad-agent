"""ADR 0073: conical features through the ADR 0066 merge, the BOM, and the
contact sheet. Kernel-free: the records are built by hand in the shape
``inspector._detected_topology_features`` emits.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cadx.bom import _hole_count
from cadx.inspector import _countersink_target, _merge_features
from cadx.renderer import _draw_with_pillow

_BORE_ID = "feat.auto_plate_cylindrical_hole_1"


def _detected_sink(**extra):
    return {
        "id": "feat.auto_plate_conical_hole_1",
        "kind": "conical_hole",
        "source_object": "obj.plate",
        "center": [0.0, 0.0, 3.5],
        "axis": [0.0, 0.0, 1.0],
        "diameter_major": 12.0,
        "diameter_minor": 6.0,
        "included_angle_deg": 90.0,
        "depth": 3.0,
        "convex": False,
        "countersink_of": _BORE_ID,
        "detected": True,
        **extra,
    }


def _detected_bore(**extra):
    return {
        "id": _BORE_ID,
        "kind": "cylindrical_hole",
        "source_object": "obj.plate",
        "center": [0.0, 0.0, -1.5],
        "axis": [0.0, 0.0, 1.0],
        "diameter": 6.0,
        "convex": False,
        "through": True,
        "detected": True,
        **extra,
    }


def _published_sink(**extra):
    # Centre on the top face: conical publications match by axis line.
    return {"id": "feat.sink", "kind": "conical_hole", "center": [0, 0, 5], **extra}


def test_conical_publication_is_confirmed_on_its_axis_and_gains_facts():
    [merged] = _merge_features([_published_sink(diameter_major=12, included_angle_deg=90)], [_detected_sink()])

    assert merged["id"] == "feat.sink"
    assert merged["confirmed_by_detection"] is True
    assert merged["diameter_major"] == 12
    assert merged["diameter_minor"] == 6.0
    assert merged["depth"] == 3.0
    assert merged["detected_fields"] == ["axis", "convex", "countersink_of", "depth", "diameter_minor"]
    assert "detected" not in merged


def test_conical_publication_off_the_axis_is_not_confirmed():
    merged = _merge_features([_published_sink(center=[1, 0, 5])], [_detected_sink()])

    assert len(merged) == 2
    assert "confirmed_by_detection" not in merged[0]


@pytest.mark.parametrize(
    "stated",
    [
        pytest.param({"diameter_major": 12.1}, id="major"),
        pytest.param({"diameter_minor": 5.9}, id="minor"),
        pytest.param({"included_angle_deg": 82}, id="angle"),
    ],
)
def test_a_stated_size_that_differs_is_not_confirmed(stated):
    """A published 82 degree countersink that measures 90 stays a discrepancy
    the agent can see, not a silent merge."""

    # Stated at the detected centre, so only the size can keep them apart.
    merged = _merge_features([_published_sink(center=[0, 0, 3.5], **stated)], [_detected_sink()])

    assert len(merged) == 2
    assert "confirmed_by_detection" not in merged[0]


def test_stated_sizes_within_tolerance_are_confirmed():
    published = _published_sink(diameter_major=12.04, diameter_minor=5.96, included_angle_deg=90.04)

    [merged] = _merge_features([published], [_detected_sink()])

    assert merged["confirmed_by_detection"] is True


def test_malformed_stated_angle_is_not_confirmed():
    published = _published_sink(center=[0, 0, 3.5], included_angle_deg="ninety")

    merged = _merge_features([published], [_detected_sink()])

    assert len(merged) == 2


@pytest.mark.parametrize("cone_first", [True, False], ids=["cone-first", "bore-first"])
def test_countersink_names_the_publication_that_absorbed_its_bore(cone_first):
    published_bore = {"id": "feat.bolt", "kind": "cylindrical_hole", "diameter": 6, "center": [0, 0, 0]}
    detected = [_detected_sink(), _detected_bore()] if cone_first else [_detected_bore(), _detected_sink()]

    merged = _merge_features([published_bore], detected)

    [sink] = [feature for feature in merged if feature["kind"] == "conical_hole"]
    assert sink["countersink_of"] == "feat.bolt"
    assert {feature["id"] for feature in merged} == {"feat.bolt", "feat.auto_plate_conical_hole_1"}


def test_countersink_of_a_bore_that_stays_detected_is_unchanged():
    merged = _merge_features([], [_detected_bore(), _detected_sink()])

    assert merged[1]["countersink_of"] == _BORE_ID


def test_published_countersink_names_the_published_bore():
    """Both a confirmed cone and a confirmed bore: the fact the cone gains is
    rewritten too, so it never names a dropped detection."""

    published_bore = {"id": "feat.bolt", "kind": "cylindrical_hole", "diameter": 6, "center": [0, 0, 0]}

    merged = _merge_features([published_bore, _published_sink()], [_detected_sink(), _detected_bore()])

    assert [feature["id"] for feature in merged] == ["feat.bolt", "feat.sink"]
    assert merged[1]["countersink_of"] == "feat.bolt"


def _sheet_publications():
    bend = {"id": "feat.plate_bend_0", "kind": "bend", "source_object": "obj.plate", "center": [20, 0, 0]}
    authored = {
        "id": "feat.plate_hole_0",
        "kind": "cylindrical_hole",
        "source_object": "obj.plate",
        "diameter": 6.0,
        "center": [45.0, 0.0, 0.0],
    }
    return bend, authored


def test_countersink_of_a_suppressed_sheet_bore_names_the_authored_hole():
    """ADR 0051 drops a folded-frame re-detection of an authored sheet hole and
    confirms the authored one; the countersink follows the confirmation."""

    bend, authored = _sheet_publications()

    merged = _merge_features([bend, authored], [_detected_bore(), _detected_sink()])

    [sink] = [feature for feature in merged if feature["kind"] == "conical_hole"]
    assert sink["countersink_of"] == "feat.plate_hole_0"


def test_countersink_of_a_bore_with_no_successor_is_removed():
    """Two suppressed bores, one authored hole: the second bore is dropped
    without confirming anything, so its countersink has nothing to name."""

    bend, authored = _sheet_publications()
    other_bore = _detected_bore(id="feat.auto_plate_cylindrical_hole_2", center=[20.0, 0.0, -1.5])
    other_sink = _detected_sink(
        id="feat.auto_plate_conical_hole_2", center=[20.0, 0.0, 3.5], countersink_of="feat.auto_plate_cylindrical_hole_2"
    )

    merged = _merge_features([bend, authored], [_detected_bore(), _detected_sink(), other_bore, other_sink])

    sinks = {feature["id"]: feature for feature in merged if feature["kind"] == "conical_hole"}
    assert sinks["feat.auto_plate_conical_hole_1"]["countersink_of"] == "feat.plate_hole_0"
    assert "countersink_of" not in sinks["feat.auto_plate_conical_hole_2"]


@pytest.mark.parametrize(
    "stated, kept_fields",
    [
        pytest.param({}, ["axis", "convex", "depth", "diameter_major", "diameter_minor", "included_angle_deg"], id="other-facts-added"),
        pytest.param(
            {"axis": [0, 0, 1], "convex": False, "depth": 3, "diameter_major": 12, "diameter_minor": 6, "included_angle_deg": 90},
            None,
            id="only-countersink-added",
        ),
    ],
)
def test_published_countersink_loses_a_reference_with_no_successor(stated, kept_fields):
    """The confirmed publication gained ``countersink_of`` from detection; the
    bore it named was dropped without a successor, so the gained fact goes
    and ``detected_fields`` stops listing it."""

    bend, authored = _sheet_publications()
    first_bore = _detected_bore(id="feat.auto_plate_cylindrical_hole_2", center=[20.0, 0.0, -1.5])

    merged = _merge_features([bend, authored, _published_sink(**stated)], [first_bore, _detected_bore(), _detected_sink()])

    [sink] = [feature for feature in merged if feature["kind"] == "conical_hole"]
    assert sink["confirmed_by_detection"] is True
    assert "countersink_of" not in sink
    assert sink.get("detected_fields") == kept_fields


@pytest.mark.parametrize("stated", [_BORE_ID, ["not", "an", "id"]], ids=["detected-id", "not-a-string"])
def test_a_stated_countersink_of_is_never_rewritten(stated):
    published_bore = {"id": "feat.bolt", "kind": "cylindrical_hole", "diameter": 6, "center": [0, 0, 0]}

    merged = _merge_features([published_bore, _published_sink(countersink_of=stated)], [_detected_bore(), _detected_sink()])

    assert merged[1]["id"] == "feat.sink"
    assert merged[1]["countersink_of"] == stated


def test_a_bore_on_another_axis_through_the_narrow_end_is_not_countersunk():
    """Same diameter and an end at the cone's narrow centre, but not parallel."""

    sink = _detected_sink()
    cross_bore = _detected_bore(axis=[1.0, 0.0, 0.0])

    assert _countersink_target(sink, [0.0, 0.0, 2.0], [(cross_bore, [[0.0, 0.0, 2.0], [-7.0, 0.0, 2.0]])]) is None
    assert _countersink_target(sink, [0.0, 0.0, 2.0], [(_detected_bore(), [[0.0, 0.0, 2.0], [0.0, 0.0, -5.0]])]) == _BORE_ID


def test_bom_counts_a_countersunk_hole_once():
    features = [_detected_bore(), _detected_sink(), _detected_sink(id="x", kind="conical_boss")]

    assert _hole_count("plate", features, single_object=True) == 1


def test_contact_sheet_labels_conical_features(tmp_path: Path):
    pytest.importorskip("PIL")
    spatial = {"units": "mm", "objects": [], "features": [_detected_bore(), _detected_sink()]}

    panels = _draw_with_pillow(tmp_path / "sheet.png", spatial)

    assert (tmp_path / "sheet.png").stat().st_size > 0
    assert len(panels) == 6
