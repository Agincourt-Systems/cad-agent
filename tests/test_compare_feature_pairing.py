"""ADR 0071: ``cadx compare`` pairs detection-numbered features by geometry.

Detected ids (``feat.auto_<label>_<kind>_<n>``) are numbered in face order, so
an added hole can renumber the others. These tests build both runs from
hand-written ``spatial.json`` files shaped like the inspector's records and
call ``compare_runs`` in process; one kernel test drives two real runs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.compare import compare_runs


def _plate():
    return {
        "id": "obj.plate",
        "bbox": {"min": [0.0, 0.0, 0.0], "max": [80.0, 20.0, 4.0], "size": [80.0, 20.0, 4.0]},
    }


def _hole(n, x, *, label="plate", **overrides):
    record = {
        "id": f"feat.auto_{label}_cylindrical_hole_{n}",
        "kind": "cylindrical_hole",
        "source_object": f"obj.{label}",
        "center": [x, 10.0, 2.0],
        "axis": [0.0, 0.0, 1.0],
        "diameter": 5.0,
        "convex": False,
        "through": True,
        "detected": True,
    }
    record.update(overrides)
    return record


def _datum(n, center, normal, area):
    return {
        "id": f"feat.auto_plate_planar_datum_{n}",
        "kind": "planar_datum",
        "source_object": "obj.plate",
        "center": center,
        "normal": normal,
        "area": area,
        "detected": True,
    }


def _compare(tmp_path, left_features, right_features, left_objects=None, right_objects=None):
    runs = []
    for name, features, objects in (
        ("left", left_features, left_objects),
        ("right", right_features, right_objects),
    ):
        run = tmp_path / name
        run.mkdir()
        spatial = {"objects": objects or [_plate()], "features": list(features)}
        (run / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
        runs.append(run)
    return compare_runs(*runs)


def test_added_hole_that_sorts_first_does_not_disturb_the_others(tmp_path):
    left = [
        _datum(1, [40.0, 10.0, 4.0], [0.0, 0.0, 1.0], 1541.1),
        _hole(1, 10.0),
        _hole(2, 30.0),
        _hole(3, 50.0),
    ]
    # The new hole at x=70 is detected first, so every old hole renumbers.
    right = [
        _datum(1, [40.0, 10.0, 4.0], [0.0, 0.0, 1.0], 1521.5),
        _hole(1, 70.0),
        _hole(2, 10.0),
        _hole(3, 30.0),
        _hole(4, 50.0),
    ]
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["added"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["removed"] == []
    # The top face lost area to the new hole; no hole is listed as changed.
    assert features["changed"] == {
        "feat.auto_plate_planar_datum_1": {"area": {"left": 1541.1, "right": 1521.5}}
    }
    assert features["renumbered"] == {
        "feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2",
        "feat.auto_plate_cylindrical_hole_2": "feat.auto_plate_cylindrical_hole_3",
        "feat.auto_plate_cylindrical_hole_3": "feat.auto_plate_cylindrical_hole_4",
    }


def test_added_part_leaves_existing_detected_features_paired(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0)]
    right = [_hole(1, 10.0), _hole(2, 30.0), _hole(1, 5.0, label="tab")]
    tab = {"id": "obj.tab", "bbox": {"min": [0, 0, 0], "max": [10, 10, 10], "size": [10, 10, 10]}}
    result = _compare(tmp_path, left, right, right_objects=[_plate(), tab])
    features = result["changes"]["features"]

    assert features["added"] == ["feat.auto_tab_cylindrical_hole_1"]
    assert features["removed"] == [] and features["changed"] == {} and features["renumbered"] == {}


def test_renumbering_alone_is_identical(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0)]
    right = [_hole(1, 30.0), _hole(2, 10.0)]
    result = _compare(tmp_path, left, right)

    assert result["changes"]["features"]["changed"] == {}
    assert result["changes"]["features"]["renumbered"] == {
        "feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2",
        "feat.auto_plate_cylindrical_hole_2": "feat.auto_plate_cylindrical_hole_1",
    }
    assert result["summary"]["identical"] is True


def test_changed_fact_in_place_is_listed_by_left_id_without_an_id_field(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0)]
    right = [_hole(1, 0.0), _hole(2, 10.0, through=False, depth=3.0), _hole(3, 30.0)]
    result = _compare(tmp_path, left, right)
    features = result["changes"]["features"]

    assert features["changed"] == {
        "feat.auto_plate_cylindrical_hole_1": {
            "depth": {"left": None, "right": 3.0},
            "through": {"left": True, "right": False},
        }
    }
    assert features["renumbered"]["feat.auto_plate_cylindrical_hole_1"] == "feat.auto_plate_cylindrical_hole_2"
    assert result["summary"]["counts"]["features_changed"] == 1


def test_hole_moved_beyond_tolerance_with_its_id_is_changed(tmp_path):
    # Pass two (same id, both unpaired) reports the move as the pre-0071 code did.
    features = _compare(tmp_path, [_hole(1, 10.0)], [_hole(1, 10.01)])["changes"]["features"]

    assert features["changed"] == {
        "feat.auto_plate_cylindrical_hole_1": {"center": {"left": [10.0, 10.0, 2.0], "right": [10.01, 10.0, 2.0]}}
    }
    assert features["added"] == features["removed"] == [] and features["renumbered"] == {}


def test_hole_moved_and_renumbered_is_removed_plus_added(tmp_path):
    # Neither pass pairs it: the geometry differs and so does the id.
    features = _compare(tmp_path, [_hole(1, 10.0)], [_hole(2, 10.01)])["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["added"] == ["feat.auto_plate_cylindrical_hole_2"]
    assert features["changed"] == {}


def test_size_beyond_tolerance_with_its_id_is_changed(tmp_path):
    features = _compare(tmp_path, [_hole(1, 10.0)], [_hole(1, 10.0, diameter=5.5)])["changes"]["features"]
    assert features["changed"] == {"feat.auto_plate_cylindrical_hole_1": {"diameter": {"left": 5.0, "right": 5.5}}}
    assert features["added"] == features["removed"] == []


def test_id_fallback_needs_same_kind_and_source_object(tmp_path):
    # Hand-made records: the same detected id on a different object or kind
    # is not the same feature.
    left = [_hole(1, 10.0), _hole(1, 20.0, id="feat.auto_x_1")]
    right = [
        _hole(1, 40.0, source_object="obj.tab"),
        _hole(1, 50.0, id="feat.auto_x_1", kind="cylindrical_boss"),
    ]
    features = _compare(tmp_path, left, right)["changes"]["features"]
    assert features["changed"] == {}
    assert features["removed"] == features["added"] == ["feat.auto_plate_cylindrical_hole_1", "feat.auto_x_1"]


def _part_faces(x0, length, holes):
    """Four planar datums of a ``length`` x 20 x 4 plate starting at ``x0``, then its holes."""

    x1 = x0 + length
    middle = (x0 + x1) / 2
    faces = [
        _datum(1, [x0, 10.0, 2.0], [-1.0, 0.0, 0.0], 80.0),
        _datum(2, [x1, 10.0, 2.0], [1.0, 0.0, 0.0], 80.0),
        _datum(3, [middle, 10.0, 4.0], [0.0, 0.0, 1.0], length * 20.0),
        _datum(4, [middle, 10.0, 0.0], [0.0, 0.0, -1.0], length * 20.0),
    ]
    return faces + [_hole(n, x) for n, x in enumerate(holes, start=1)]


def test_part_moved_5_mm_reports_its_detected_features_as_changed(tmp_path):
    left = _part_faces(0.0, 80.0, [10.0, 30.0])
    right = _part_faces(5.0, 80.0, [15.0, 35.0])
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["added"] == features["removed"] == []
    assert features["renumbered"] == {}
    assert sorted(features["changed"]) == sorted(record["id"] for record in left)
    for record in left:
        center = features["changed"][record["id"]]["center"]
        assert center["right"][0] - center["left"][0] == pytest.approx(5.0)
        assert list(features["changed"][record["id"]]) == ["center"]


def test_widened_plate_keeps_holes_and_reports_moved_faces(tmp_path):
    left = _part_faces(0.0, 80.0, [10.0, 30.0])
    right = _part_faces(0.0, 90.0, [10.0, 30.0])
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["added"] == features["removed"] == []
    # The -x end face and both holes did not move.
    assert sorted(features["changed"]) == [
        "feat.auto_plate_planar_datum_2",
        "feat.auto_plate_planar_datum_3",
        "feat.auto_plate_planar_datum_4",
    ]
    assert features["changed"]["feat.auto_plate_planar_datum_2"] == {
        "center": {"left": [80.0, 10.0, 2.0], "right": [90.0, 10.0, 2.0]}
    }
    assert set(features["changed"]["feat.auto_plate_planar_datum_3"]) == {"center", "area"}


def test_added_first_hole_with_the_others_moved_pairs_by_displacement(tmp_path):
    # Pass one finds no geometric match. Pass two (ADR 0080) makes the id
    # pass's three pairs with the least total squared displacement (75 mm^2
    # against the id pairing's 550), so the hole at x = 0 is the added one.
    left = [_hole(1, 10.0), _hole(2, 30.0), _hole(3, 50.0)]
    right = [_hole(1, 0.0), _hole(2, 15.0), _hole(3, 35.0), _hole(4, 55.0)]
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["added"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["removed"] == []
    assert {fid: change["center"]["right"][0] for fid, change in features["changed"].items()} == {
        "feat.auto_plate_cylindrical_hole_1": 15.0,
        "feat.auto_plate_cylindrical_hole_2": 35.0,
        "feat.auto_plate_cylindrical_hole_3": 55.0,
    }
    assert all(list(change) == ["center"] for change in features["changed"].values())
    assert features["renumbered"] == {
        "feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2",
        "feat.auto_plate_cylindrical_hole_2": "feat.auto_plate_cylindrical_hole_3",
        "feat.auto_plate_cylindrical_hole_3": "feat.auto_plate_cylindrical_hole_4",
    }


def test_difference_within_tolerance_pairs_and_is_not_a_change(tmp_path):
    right = [_hole(1, 0.0), _hole(2, 10.0 + 1e-8, diameter=5.0 + 1e-9)]
    result = _compare(tmp_path, [_hole(1, 10.0)], right)
    assert result["changes"]["features"]["changed"] == {}
    assert result["changes"]["features"]["added"] == ["feat.auto_plate_cylindrical_hole_1"]


def test_axis_pairs_and_compares_up_to_sign(tmp_path):
    right = [_hole(1, 0.0), _hole(2, 10.0, axis=[0.0, 0.0, -1.0])]
    result = _compare(tmp_path, [_hole(1, 10.0)], right)
    features = result["changes"]["features"]

    assert features["removed"] == []
    assert features["changed"] == {}
    assert features["renumbered"] == {"feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2"}


def test_planar_normal_keeps_its_sign(tmp_path):
    # An outward normal that flips is a different face (ids differ, so the
    # id fallback does not pair them either).
    left = [_datum(1, [40.0, 10.0, 2.0], [0.0, 0.0, 1.0], 100.0)]
    right = [_datum(2, [40.0, 10.0, 2.0], [0.0, 0.0, -1.0], 100.0)]
    features = _compare(tmp_path, left, right)["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_planar_datum_1"]
    assert features["added"] == ["feat.auto_plate_planar_datum_2"]


def test_kind_must_match(tmp_path):
    boss = _hole(1, 10.0, id="feat.auto_plate_cylindrical_boss_1", kind="cylindrical_boss", convex=True)
    features = _compare(tmp_path, [_hole(1, 10.0)], [boss])["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["added"] == ["feat.auto_plate_cylindrical_boss_1"]


def test_source_object_must_match(tmp_path):
    tab = {"id": "obj.tab", "bbox": {"min": [0, 0, 0], "max": [1, 1, 1], "size": [1, 1, 1]}}
    left = [_hole(1, 10.0)]
    right = [_hole(1, 10.0, label="tab")]
    features = _compare(tmp_path, left, right, [_plate(), tab], [_plate(), tab])["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["added"] == ["feat.auto_tab_cylindrical_hole_1"]


def test_locating_fact_on_one_side_only_does_not_pair(tmp_path):
    right = _hole(2, 10.0)
    del right["diameter"]
    features = _compare(tmp_path, [_hole(1, 10.0)], [right])["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_cylindrical_hole_1"]
    assert features["added"] == ["feat.auto_plate_cylindrical_hole_2"]


def test_malformed_locating_fact_does_not_pair(tmp_path):
    left = [_hole(1, 10.0, center=[10.0, 10.0]), _hole(2, 20.0, diameter="5")]
    right = [_hole(3, 10.0, center=[10.0, 10.0, 2.0]), _hole(4, 20.0, diameter="5")]
    features = _compare(tmp_path, left, right)["changes"]["features"]
    assert features["removed"] == ["feat.auto_plate_cylindrical_hole_1", "feat.auto_plate_cylindrical_hole_2"]
    assert features["added"] == ["feat.auto_plate_cylindrical_hole_3", "feat.auto_plate_cylindrical_hole_4"]


def test_nearest_candidate_wins_and_each_record_pairs_once(tmp_path):
    # All four pairings are within tolerance (10 * 1e-6 = 1e-5); the exact
    # matches must win over the id order.
    left = [_hole(1, 10.0), _hole(2, 10.000004)]
    right = [_hole(1, 10.000004), _hole(2, 10.0), _hole(3, 10.0)]
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert features["renumbered"] == {
        "feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2",
        "feat.auto_plate_cylindrical_hole_2": "feat.auto_plate_cylindrical_hole_1",
    }
    # hole_3 coincides with left hole_1, which is already paired.
    assert features["added"] == ["feat.auto_plate_cylindrical_hole_3"]
    assert features["removed"] == []


def test_ties_break_by_ids(tmp_path):
    # Two coincident records on each side: equal distances, so the id order decides.
    left = [_hole(4, 10.0), _hole(3, 10.0)]
    right = [_hole(9, 10.0), _hole(8, 10.0)]
    features = _compare(tmp_path, left, right)["changes"]["features"]
    assert features["renumbered"] == {
        "feat.auto_plate_cylindrical_hole_3": "feat.auto_plate_cylindrical_hole_8",
        "feat.auto_plate_cylindrical_hole_4": "feat.auto_plate_cylindrical_hole_9",
    }


def test_authored_ids_pair_by_id_even_with_auto_prefix_or_detected_flag(tmp_path):
    prefixed = _hole(1, 10.0)
    del prefixed["detected"]  # hand-published with an auto-looking id
    flagged = _hole(1, 20.0, id="feat.mount", detected=True)
    left = [prefixed, flagged]
    right = [dict(prefixed, center=[11.0, 10.0, 2.0]), dict(flagged, center=[21.0, 10.0, 2.0])]
    features = _compare(tmp_path, left, right)["changes"]["features"]

    assert sorted(features["changed"]) == ["feat.auto_plate_cylindrical_hole_1", "feat.mount"]
    assert features["added"] == features["removed"] == []
    assert features["renumbered"] == {}


def test_id_authored_on_one_side_pairs_by_id(tmp_path):
    authored = _hole(1, 10.0)
    del authored["detected"]
    detected = _hole(1, 40.0)
    features = _compare(tmp_path, [authored], [detected])["changes"]["features"]
    assert set(features["changed"]["feat.auto_plate_cylindrical_hole_1"]) == {"center", "detected"}
    assert features["added"] == features["removed"] == []


def test_detected_record_without_locating_facts_pairs_by_id(tmp_path):
    left = {"id": "feat.auto_plate_thing_1", "kind": "thing", "source_object": "obj.plate", "detected": True, "n": 1}
    features = _compare(tmp_path, [left], [dict(left, n=2)])["changes"]["features"]
    assert features["changed"] == {"feat.auto_plate_thing_1": {"n": {"left": 1, "right": 2}}}
    assert features["added"] == features["removed"] == []


def test_runs_with_only_authored_ids_report_empty_renumbered(tmp_path):
    authored = {"id": "feat.hole", "kind": "cylindrical_hole", "center": [1.0, 2.0, 3.0], "diameter": 5.0}
    features = _compare(tmp_path, [authored], [dict(authored)])["changes"]["features"]
    assert features == {"added": [], "removed": [], "changed": {}, "renumbered": {}}


# --- through the real CLI ----------------------------------------------------


def _run_cadx(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


@pytest.mark.kernel
def test_cli_compare_real_plate_with_one_added_hole(tmp_path):
    pytest.importorskip("build123d")
    design = tmp_path / "design.py"
    design.write_text(
        """
from build123d import Box, Cylinder, Pos
from cadx import publish


def build(params):
    plate = Box(80, 20, 4)
    for x in params["holes"]:
        plate -= Pos(x, 0, 0) * Cylinder(2.5, 10)
    publish("plate", plate)
""",
        encoding="utf-8",
    )
    (tmp_path / "a.yaml").write_text("holes: [-20, 0, 20]\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("holes: [-30, -20, 0, 20]\n", encoding="utf-8")

    dirs = []
    for params in ("a.yaml", "b.yaml"):
        run = _run_cadx(tmp_path, "run", str(design), "--params", params)
        assert run.returncode == 0, run.stderr
        dirs.append(str(tmp_path / json.loads(run.stdout)["artifact_dir"]))

    result = _run_cadx(tmp_path, "compare", *dirs)
    assert result.returncode == 0, result.stderr
    features = json.loads(result.stdout)["changes"]["features"]
    spatial = [json.loads((Path(d) / "spatial.json").read_text()) for d in dirs]
    holes = [{f["id"]: f["center"] for f in s["features"] if f["kind"] == "cylindrical_hole"} for s in spatial]

    added_holes = [fid for fid in features["added"] if "cylindrical_hole" in fid]
    assert len(added_holes) == 1
    assert holes[1][added_holes[0]][0] == pytest.approx(-30.0)
    assert not [fid for fid in features["removed"] if "cylindrical_hole" in fid]
    assert not [fid for fid in features["changed"] if "cylindrical_hole" in fid]
    # Each of the three old holes pairs with the new-run hole at its center.
    for left_id, center in holes[0].items():
        right_id = features["renumbered"].get(left_id, left_id)
        assert holes[1][right_id] == pytest.approx(center)
