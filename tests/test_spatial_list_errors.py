"""A ``spatial.json`` whose object or feature list is not a list fails each
check that reads it with an error naming ``spatial.json`` (LOG 2026-12-01,
proposal B3), instead of a ``TypeError`` from iterating ``None``.

A missing key still means "no objects" or "no features". Kernel-free.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.evaluate import evaluate_run


NO_OBJECTS = "spatial.json has no object list: 'objects' is null"
NO_FEATURES = "spatial.json has no feature list: 'features' is null"

PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [10, 10, 10], "size": [10, 10, 10]}}
HOLE = {"id": "feat.h", "kind": "cylindrical_hole", "diameter": 6.0, "axis": [0, 0, 1], "center": [5, 5, 0]}


def _evaluate(tmp_path: Path, spatial: dict, checks: list[dict]) -> dict[str, dict]:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    (run_dir / "bends.json").write_text(json.dumps({"bends": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    evaluate_run(run_dir, requirements)
    records = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    return {record["id"]: record for record in records}


# One check per site in evaluate.py that reads spatial["objects"].
_OBJECT_CHECKS = [
    {"id": "dimension", "type": "dimension", "target": "obj.plate.bbox.size.x", "equals": 10},
    {"id": "topology", "type": "topology", "target": "obj.plate.topology.faces", "equals": 6},
    {"id": "clearance", "type": "clearance", "between": ["obj.plate", "obj.other"], "min": 1},
    {"id": "interference_all", "type": "interference"},
    {"id": "interference_between", "type": "interference", "between": ["obj.plate", "obj.other"]},
    {"id": "bend_object", "type": "bend", "object": "obj.plate", "count": 0},
    {"id": "com_object", "type": "center_of_mass", "target": "obj.plate.bbox.min", "expected": [0, 0, 0]},
    {"id": "stability_object", "type": "stability", "target": "obj.plate.bbox.min", "support": [[0, 0], [1, 0], [0, 1]]},
    {
        "id": "cone_apex_center",
        "type": "view_cone",
        "apex": "obj.plate.center",
        "axis": [0, 0, 1],
        "half_angle_deg": 30,
        "targets": [[0, 0, 10]],
    },
    {
        "id": "cone_apex_path",
        "type": "view_cone",
        "apex": "obj.plate.bbox.min",
        "axis": [0, 0, 1],
        "half_angle_deg": 30,
        "targets": [[0, 0, 10]],
    },
    {
        "id": "cone_target",
        "type": "view_cone",
        "apex": [0, 0, 0],
        "axis": [0, 0, 1],
        "half_angle_deg": 30,
        "targets": ["obj.plate"],
    },
    {
        "id": "cone_occluder",
        "type": "view_cone",
        "apex": [0, 0, 0],
        "axis": [0, 0, 1],
        "half_angle_deg": 30,
        "targets": [[0, 0, 10]],
        "occluders": ["obj.plate"],
    },
]

# One check per site that reads spatial["features"].
_FEATURE_CHECKS = [
    {"id": "feature_count", "type": "feature_count", "kind": "cylindrical_hole", "equals": 1},
    {"id": "feature_dimension", "type": "feature_dimension", "property": "diameter", "equals": 6},
    {"id": "feature_alignment", "type": "feature_alignment", "features": [{"id": "feat.h"}, {"id": "feat.h"}]},
]


def test_null_objects_names_spatial_json_in_every_object_check(tmp_path):
    records = _evaluate(tmp_path, {"objects": None, "features": [HOLE]}, _OBJECT_CHECKS)

    for check in _OBJECT_CHECKS:
        record = records[check["id"]]
        assert record["status"] == "fail", record
        assert record["error"] == NO_OBJECTS, record


def test_null_features_names_spatial_json_in_every_feature_check(tmp_path):
    records = _evaluate(tmp_path, {"objects": [PLATE], "features": None}, _FEATURE_CHECKS)

    for check in _FEATURE_CHECKS:
        record = records[check["id"]]
        assert record["status"] == "fail", record
        assert record["error"] == NO_FEATURES, record


@pytest.mark.parametrize(
    ("value", "shown"), [({"plate": PLATE}, "dict"), ("plate", "str"), (3, "int")], ids=["mapping", "string", "number"]
)
def test_any_non_list_objects_value_is_named(tmp_path, value, shown):
    records = _evaluate(tmp_path, {"objects": value}, [_OBJECT_CHECKS[0]])

    assert records["dimension"]["error"] == f"spatial.json has no object list: 'objects' is {shown}"


def test_a_missing_list_still_means_none_published(tmp_path):
    """Absent keys are the "nothing published" case and keep their behavior."""

    records = _evaluate(
        tmp_path,
        {},
        [
            {"id": "interference", "type": "interference"},
            {"id": "holes", "type": "feature_count", "kind": "cylindrical_hole", "equals": 0},
            {"id": "dimension", "type": "dimension", "target": "obj.plate.bbox.size.x", "equals": 10},
        ],
    )

    # No objects leaves no pair to measure, which fails (D6) without naming spatial.json.
    assert records["interference"]["status"] == "fail"
    assert records["interference"]["error"] == (
        "interference needs two objects to compare: the run has 0 objects, no pair to measure"
    )
    assert records["holes"]["status"] == "pass" and records["holes"]["observed"] == 0
    assert records["dimension"]["status"] == "fail" and "spatial.json" not in records["dimension"]["error"]


def test_other_checks_still_evaluate(tmp_path):
    """The bad list fails only the checks that read it (ADR 0021 boundary)."""

    records = _evaluate(
        tmp_path,
        {"objects": None, "features": [HOLE]},
        [_OBJECT_CHECKS[0], _FEATURE_CHECKS[0]],
    )

    assert records["dimension"]["error"] == NO_OBJECTS
    assert records["feature_count"]["status"] == "pass"
