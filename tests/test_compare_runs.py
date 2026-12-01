"""ADR 0065: ``cadx compare`` reports added/removed objects and features,
per-object metric deltas, check status changes, and a summary an agent can
branch on.

Most tests are kernel-free: they write two small ``spatial.json`` files by
hand and call ``compare_runs`` in process. One test drives the real CLI on two
real runs.
"""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.compare import compare_runs


def _object(object_id, **overrides):
    record = {
        "id": object_id,
        "label": object_id.removeprefix("obj."),
        "role": "part",
        "bbox": {"min": [0.0, 0.0, 0.0], "max": [10.0, 20.0, 4.0], "size": [10.0, 20.0, 4.0]},
        "mass_properties": {"volume": 800.0, "area": 640.0, "center_of_mass": [5.0, 10.0, 2.0]},
        "topology": {"solids": 1, "faces": 6, "edges": 12, "vertices": 8},
    }
    record.update(overrides)
    return record


def _feature(feature_id, **overrides):
    record = {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "diameter": 5.0,
        "center": [2.0, 2.0, 2.0],
        "source_object": "obj.plate",
    }
    record.update(overrides)
    return record


def _spatial(objects, features=()):
    return {"schema_version": "1.0", "units": "mm", "objects": list(objects), "features": list(features)}


def _write_run(path: Path, spatial, checks=None) -> Path:
    path.mkdir(parents=True)
    (path / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    if checks is not None:
        records = [{"id": cid, "type": "dimension", "status": status} for cid, status in checks.items()]
        (path / "checks.json").write_text(json.dumps({"checks": records}), encoding="utf-8")
    return path


def _compare(tmp_path, left, right, left_checks=None, right_checks=None):
    return compare_runs(
        _write_run(tmp_path / "left", left, left_checks),
        _write_run(tmp_path / "right", right, right_checks),
    )


def test_identical_runs_keep_legacy_keys_and_report_identical(tmp_path):
    spatial = _spatial([_object("obj.plate")], [_feature("feat.hole")])
    result = _compare(tmp_path, spatial, copy.deepcopy(spatial), {"w": "pass"}, {"w": "pass"})

    assert result["status"] == "ok"
    assert result["left"] == str(tmp_path / "left")
    assert result["right"] == str(tmp_path / "right")
    assert result["changes"]["objects"]["obj.plate"]["bbox.size"] == [0.0, 0.0, 0.0]
    summary = result["summary"]
    assert summary["identical"] is True
    assert summary["checks_compared"] is True
    assert summary["tolerance"] == {"relative": 1e-6, "absolute": 1e-6}
    assert set(summary["counts"].values()) == {0}


def test_added_and_removed_objects_are_listed_and_counted(tmp_path):
    left = _spatial([_object("obj.plate"), _object("obj.old")])
    right = _spatial([_object("obj.plate"), _object("obj.new_b"), _object("obj.new_a")])
    result = _compare(tmp_path, left, right)

    assert result["changes"]["objects_added"] == ["obj.new_a", "obj.new_b"]
    assert result["changes"]["objects_removed"] == ["obj.old"]
    # Only shared objects carry deltas, as before.
    assert list(result["changes"]["objects"]) == ["obj.plate"]
    counts = result["summary"]["counts"]
    assert (counts["objects_added"], counts["objects_removed"], counts["objects_changed"]) == (2, 1, 0)
    assert result["summary"]["identical"] is False


def test_moved_object_reports_min_max_center_com_and_placement_deltas(tmp_path):
    left_obj = _object("obj.plate", placement={"position": [0.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0]})
    right_obj = _object(
        "obj.plate",
        bbox={"min": [5.0, 0.0, 0.0], "max": [15.0, 20.0, 4.0], "size": [10.0, 20.0, 4.0]},
        mass_properties={"volume": 800.0, "area": 640.0, "center_of_mass": [10.0, 10.0, 2.0]},
        placement={"position": [5.0, 0.0, 0.0], "orientation": [0.0, 0.0, 90.0]},
    )
    result = _compare(tmp_path, _spatial([left_obj]), _spatial([right_obj]))
    deltas = result["changes"]["objects"]["obj.plate"]

    assert deltas["bbox.size"] == [0.0, 0.0, 0.0]
    assert deltas["bbox.min"] == [5.0, 0.0, 0.0]
    assert deltas["bbox.max"] == [5.0, 0.0, 0.0]
    assert deltas["bbox.center"] == [5.0, 0.0, 0.0]
    assert deltas["mass_properties.center_of_mass"] == [5.0, 0.0, 0.0]
    assert deltas["placement.position"] == [5.0, 0.0, 0.0]
    assert deltas["placement.orientation"] == [0.0, 0.0, 90.0]
    assert deltas["mass_properties.volume"] == 0.0
    assert "one_sided" not in deltas
    assert result["summary"]["counts"]["objects_changed"] == 1
    assert result["summary"]["identical"] is False


def test_scalar_and_topology_deltas(tmp_path):
    left_obj = _object("obj.plate")
    left_obj["mass_properties"]["mass"] = 2.0
    right_obj = _object(
        "obj.plate",
        mass_properties={"volume": 700.0, "area": 660.0, "center_of_mass": [5.0, 10.0, 2.0], "mass": 1.75},
        topology={"solids": 1, "faces": 7, "edges": 15, "vertices": 10},
    )
    deltas = _compare(tmp_path, _spatial([left_obj]), _spatial([right_obj]))["changes"]["objects"]["obj.plate"]

    assert deltas["mass_properties.volume"] == pytest.approx(-100.0)
    assert deltas["mass_properties.area"] == pytest.approx(20.0)
    assert deltas["mass_properties.mass"] == pytest.approx(-0.25)
    assert deltas["topology.faces"] == 1
    assert deltas["topology.edges"] == 3
    assert deltas["topology.vertices"] == 2
    assert deltas["topology.solids"] == 0


def test_metric_on_one_side_is_listed_not_differenced(tmp_path):
    right_obj = _object("obj.plate")
    right_obj["mass_properties"]["mass"] = 2.0  # a material was assigned
    left_obj = _object("obj.plate")
    del left_obj["topology"]
    result = _compare(tmp_path, _spatial([left_obj]), _spatial([right_obj]))
    deltas = result["changes"]["objects"]["obj.plate"]

    assert "mass_properties.mass" not in deltas
    assert "topology.faces" not in deltas
    assert deltas["one_sided"] == [
        "mass_properties.mass",
        "topology.edges",
        "topology.faces",
        "topology.solids",
        "topology.vertices",
    ]
    assert result["summary"]["counts"]["objects_changed"] == 1
    assert result["summary"]["identical"] is False


def test_object_without_bbox_compares_its_other_metrics(tmp_path):
    left_obj = _object("obj.plate")
    del left_obj["bbox"]
    right_obj = _object("obj.plate")
    del right_obj["bbox"]
    deltas = _compare(tmp_path, _spatial([left_obj]), _spatial([right_obj]))["changes"]["objects"]["obj.plate"]

    assert "bbox.size" not in deltas and "bbox.center" not in deltas
    assert deltas["mass_properties.volume"] == 0.0


def test_differences_within_tolerance_are_identical(tmp_path):
    left_obj = _object("obj.plate")
    right_obj = _object(
        "obj.plate",
        bbox={"min": [0.0, 0.0, 0.0], "max": [10.0 + 1e-9, 20.0, 4.0], "size": [10.0 + 1e-9, 20.0, 4.0]},
        mass_properties={"volume": 800.0 * (1 + 1e-7), "area": 640.0, "center_of_mass": [5.0, 10.0, 2.0]},
    )
    feature_right = _feature("feat.hole", diameter=5.0 + 1e-8)
    result = _compare(
        tmp_path, _spatial([left_obj], [_feature("feat.hole")]), _spatial([right_obj], [feature_right])
    )

    assert result["summary"]["identical"] is True
    assert result["changes"]["features"]["changed"] == {}
    # Deltas are still the raw differences.
    assert result["changes"]["objects"]["obj.plate"]["bbox.size"][0] == pytest.approx(1e-9)


def test_difference_just_beyond_tolerance_is_not_identical(tmp_path):
    right_obj = _object(
        "obj.plate",
        mass_properties={"volume": 800.0 * (1 + 1e-5), "area": 640.0, "center_of_mass": [5.0, 10.0, 2.0]},
    )
    result = _compare(tmp_path, _spatial([_object("obj.plate")]), _spatial([right_obj]))
    assert result["summary"]["identical"] is False
    assert result["summary"]["counts"]["objects_changed"] == 1


def test_features_added_removed_and_changed_with_field_names(tmp_path):
    left = _spatial(
        [_object("obj.plate")],
        [_feature("feat.keep"), _feature("feat.gone"), _feature("feat.resized"), {"kind": "no_id"}],
    )
    right = _spatial(
        [_object("obj.plate")],
        [
            _feature("feat.keep"),
            _feature("feat.resized", diameter=6.0, center=[2.0, 3.0, 2.0], through=True),
            _feature("feat.new"),
        ],
    )
    result = _compare(tmp_path, left, right)
    features = result["changes"]["features"]

    assert features["added"] == ["feat.new"]
    assert features["removed"] == ["feat.gone"]
    assert features["changed"] == {
        "feat.resized": {
            "center": {"left": [2.0, 2.0, 2.0], "right": [2.0, 3.0, 2.0]},
            "diameter": {"left": 5.0, "right": 6.0},
            "through": {"left": None, "right": True},
        }
    }
    counts = result["summary"]["counts"]
    assert (counts["features_added"], counts["features_removed"], counts["features_changed"]) == (1, 1, 1)


def test_feature_nested_dict_and_type_changes_are_detected(tmp_path):
    left_feature = _feature(
        "feat.h", bbox={"min": [0, 0, 0], "max": [1, 1, 1]}, kind="cylindrical_hole", through=True, tags={"a": 1}
    )
    right_feature = _feature(
        "feat.h", bbox={"min": [0, 0, 0], "max": [1, 1, 2]}, kind="cylindrical_boss", through=False, tags={"b": 1}
    )
    result = _compare(
        tmp_path, _spatial([_object("obj.plate")], [left_feature]), _spatial([_object("obj.plate")], [right_feature])
    )
    assert set(result["changes"]["features"]["changed"]["feat.h"]) == {"bbox", "kind", "through", "tags"}


def test_boolean_is_not_equal_to_a_number(tmp_path):
    # True == 1 in Python; a flag that became a count is still a change.
    result = _compare(
        tmp_path,
        _spatial([_object("obj.plate")], [_feature("feat.h", through=True)]),
        _spatial([_object("obj.plate")], [_feature("feat.h", through=1)]),
    )
    assert list(result["changes"]["features"]["changed"]["feat.h"]) == ["through"]


def test_feature_list_length_change_is_detected(tmp_path):
    left_feature = _feature("feat.h", center=[1.0, 2.0])
    right_feature = _feature("feat.h", center=[1.0, 2.0, 3.0])
    result = _compare(
        tmp_path, _spatial([_object("obj.plate")], [left_feature]), _spatial([_object("obj.plate")], [right_feature])
    )
    assert list(result["changes"]["features"]["changed"]["feat.h"]) == ["center"]


def test_check_status_changes_with_old_and_new_status(tmp_path):
    spatial = _spatial([_object("obj.plate")])
    result = _compare(
        tmp_path,
        spatial,
        copy.deepcopy(spatial),
        {"width": "pass", "holes": "fail", "same": "pass", "dropped": "pass"},
        {"width": "fail", "holes": "pass", "same": "pass", "fresh": "fail"},
    )
    checks = result["changes"]["checks"]

    assert checks["changed"] == {
        "holes": {"left": "fail", "right": "pass"},
        "width": {"left": "pass", "right": "fail"},
    }
    assert checks["added"] == ["fresh"]
    assert checks["removed"] == ["dropped"]
    counts = result["summary"]["counts"]
    assert (counts["checks_changed"], counts["checks_added"], counts["checks_removed"]) == (2, 1, 1)
    assert result["summary"]["identical"] is False


def test_checks_are_null_when_either_run_lacks_checks_json(tmp_path):
    spatial = _spatial([_object("obj.plate")])
    result = _compare(tmp_path, spatial, copy.deepcopy(spatial), {"width": "pass"}, None)

    assert result["changes"]["checks"] is None
    assert result["summary"]["checks_compared"] is False
    assert result["summary"]["identical"] is True


def test_missing_spatial_json_raises_value_error_naming_the_run(tmp_path):
    right = _write_run(tmp_path / "right", _spatial([_object("obj.plate")]))
    empty = tmp_path / "failed_run"
    empty.mkdir()
    with pytest.raises(ValueError) as info:
        compare_runs(empty, right)
    assert str(empty) in str(info.value)
    assert "spatial.json" in str(info.value)


# --- through the real CLI ----------------------------------------------------


def _run_cadx(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


def test_cli_compare_without_spatial_json_is_a_json_error_without_traceback(tmp_path):
    good = _write_run(tmp_path / "good", _spatial([_object("obj.plate")]))
    empty = tmp_path / "empty"
    empty.mkdir()

    result = _run_cadx(tmp_path, "compare", str(empty), str(good))

    assert result.returncode != 0
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert "spatial.json" in payload["message"] and str(empty) in payload["message"]
    assert result.stderr == ""


@pytest.mark.kernel
def test_cli_compare_two_real_runs_reports_added_part_and_moved_hole(tmp_path):
    pytest.importorskip("build123d")
    design = tmp_path / "design.py"
    design.write_text(
        """
from build123d import Box, Pos
from cadx import publish, publish_feature


def build(params):
    publish("plate", Box(80, 20, 4))
    publish_feature("hole", kind="cylindrical_hole", diameter=5, center=[params["hole_x"], 0, 0])
    if params.get("with_tab"):
        publish("tab", Pos(60, 0, 0) * Box(10, 10, 10))
""",
        encoding="utf-8",
    )
    (tmp_path / "a.yaml").write_text("hole_x: 10\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("hole_x: 12\nwith_tab: true\n", encoding="utf-8")

    dirs = []
    for params in ("a.yaml", "b.yaml"):
        run = _run_cadx(tmp_path, "run", str(design), "--params", params)
        assert run.returncode == 0, run.stderr
        dirs.append(str(tmp_path / json.loads(run.stdout)["artifact_dir"]))

    result = _run_cadx(tmp_path, "compare", *dirs)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)

    assert payload["status"] == "ok"
    assert payload["changes"]["objects"]["obj.plate"]["bbox.size"] == [0, 0, 0]
    assert payload["changes"]["objects_added"] == ["obj.tab"]
    assert payload["changes"]["objects_removed"] == []
    assert payload["changes"]["features"]["changed"]["feat.hole"]["center"] == {
        "left": [10, 0, 0],
        "right": [12, 0, 0],
    }
    assert payload["changes"]["checks"] is None
    assert payload["summary"]["identical"] is False
    assert payload["summary"]["counts"]["objects_added"] == 1
