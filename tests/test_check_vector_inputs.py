"""The ADR 0072 vector rule at the check sites it did not yet cover
(LOG 2026-12-01, proposal C8).

A 3-vector read by ``center_of_mass``, ``stability``, ``feature_alignment``,
``clearance``, or ``interference`` (from the check or from ``spatial.json``)
must be three finite real numbers. A short vector used to raise a bare
``IndexError``, a long one was silently truncated, a numeric string was
coerced by ``float``, and a boolean read as 0 or 1. Each now fails the one
check with an error naming the field. Kernel-free; drives ``cadx evaluate``
in process and parses ``checks.json`` strictly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from cadx.cli import main


INF = float("inf")
NAN = float("nan")


def _reject_constant(name: str) -> None:
    raise AssertionError(f"non-finite JSON constant {name}")


def _evaluate(tmp_path: Path, spatial: dict, checks: list[dict], capsys) -> dict[str, dict]:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    # json.dumps writes NaN/Infinity tokens, which json.loads (and so cadx) reads back.
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(yaml.safe_dump({"checks": checks}), encoding="utf-8")
    main(["evaluate", str(run_dir), "--requirements", str(requirements)])
    json.loads(capsys.readouterr().out, parse_constant=_reject_constant)
    text = (run_dir / "checks.json").read_text(encoding="utf-8")
    return {record["id"]: record for record in json.loads(text, parse_constant=_reject_constant)["checks"]}


# Each bad vector and the reason require_vector3 gives for it.
BAD_VECTORS = [
    ([1, 2], "2 components"),
    ([1, 2, 3, 4], "4 components"),
    ([True, 0, 0], "not a number"),
    (["1", "2", "3"], "not a number"),
    ("123", "not a sequence"),
    ([0, INF, 0], "not finite"),
    ([0, 0, NAN], "not finite"),
]
BAD_IDS = ["short", "long", "bool", "strings", "string", "inf", "nan"]
# ADR 0084: a non-finite component no longer reaches these sites. It fails
# requirement validation, and a spatial.json holding one is rejected when
# read; the tests at the end of this file cover both.
BAD_VECTORS, BAD_IDS = (
    [case for case, case_id in zip(BAD_VECTORS, BAD_IDS, strict=True) if case_id not in ("inf", "nan")],
    [case_id for case_id in BAD_IDS if case_id not in ("inf", "nan")],
)
# Requirement validation (ADR 0060) already rejects a check value that is not
# a list, so the check-side sites see only list-shaped bad vectors.
BAD_LISTS = [case for case, case_id in zip(BAD_VECTORS, BAD_IDS, strict=True) if case_id != "string"]
LIST_IDS = [case_id for case_id in BAD_IDS if case_id != "string"]


# --- center of mass from spatial.json ----------------------------------------


@pytest.mark.parametrize(("vector", "reason"), BAD_VECTORS, ids=BAD_IDS)
def test_bad_assembly_center_of_mass_is_named(tmp_path, capsys, vector, reason):
    spatial = {"objects": [], "assembly": {"center_of_mass": vector}}
    checks = [
        {"id": "com", "type": "center_of_mass", "expected": [1, 2, 3], "tolerance": 100},
        {"id": "stable", "type": "stability", "support": [[-50, -50], [50, -50], [0, 50]]},
    ]
    records = _evaluate(tmp_path, spatial, checks, capsys)
    for record in records.values():
        assert record["status"] == "fail"
        assert "spatial.json assembly center_of_mass" in record["error"]
        assert reason in record["error"]


@pytest.mark.parametrize(("vector", "reason"), BAD_VECTORS, ids=BAD_IDS)
def test_bad_object_center_of_mass_is_named(tmp_path, capsys, vector, reason):
    spatial = {"objects": [{"label": "plate", "mass_properties": {"center_of_mass": vector}}]}
    target = "obj.plate.mass_properties.center_of_mass"
    checks = [{"id": "com", "type": "center_of_mass", "target": target, "expected": [1, 2, 3], "tolerance": 100}]
    record = _evaluate(tmp_path, spatial, checks, capsys)["com"]
    assert record["status"] == "fail"
    assert f"center of mass target {target!r}" in record["error"]
    assert reason in record["error"]


# --- center_of_mass check inputs --------------------------------------------

COM_SPATIAL = {"objects": [], "assembly": {"center_of_mass": [1.0, 2.0, 3.0]}}


@pytest.mark.parametrize(("vector", "reason"), BAD_LISTS, ids=LIST_IDS)
@pytest.mark.parametrize("bound", ["min", "max"])
def test_bad_region_bound_is_named(tmp_path, capsys, bound, vector, reason):
    region = {"min": [-10, -10, -10], "max": [10, 10, 10]}
    region[bound] = vector
    checks = [{"id": "com", "type": "center_of_mass", "region": region}]
    record = _evaluate(tmp_path, COM_SPATIAL, checks, capsys)["com"]
    assert record["status"] == "fail"
    assert f"center_of_mass region.{bound}" in record["error"]
    assert reason in record["error"]


@pytest.mark.parametrize(("vector", "reason"), BAD_LISTS, ids=LIST_IDS)
def test_bad_expected_is_named(tmp_path, capsys, vector, reason):
    checks = [{"id": "com", "type": "center_of_mass", "expected": vector, "tolerance": 100}]
    record = _evaluate(tmp_path, COM_SPATIAL, checks, capsys)["com"]
    assert record["status"] == "fail"
    assert "center_of_mass expected" in record["error"]
    assert reason in record["error"]


def test_valid_center_of_mass_records_are_unchanged(tmp_path, capsys):
    checks = [
        {"id": "point", "type": "center_of_mass", "expected": [1, 2, 3.5], "tolerance": 1},
        {"id": "box", "type": "center_of_mass", "region": {"min": [0, 0, 0], "max": [2, 2, 2]}},
    ]
    records = _evaluate(tmp_path, COM_SPATIAL, checks, capsys)
    assert records["point"] == {
        "id": "point",
        "type": "center_of_mass",
        "status": "pass",
        "observed": [1.0, 2.0, 3.0],
        "expected": [1.0, 2.0, 3.5],
        "tolerance": 1,
    }
    assert records["box"] == {
        "id": "box",
        "type": "center_of_mass",
        "status": "fail",
        "observed": [1.0, 2.0, 3.0],
        "expected": {"min": [0, 0, 0], "max": [2, 2, 2]},
        "tolerance": 0,
    }


# --- feature_alignment: every selected feature's center and axis -------------


def _hole(feature_id: str, center: list) -> dict:
    return {"id": feature_id, "kind": "cylindrical_hole", "center": center, "axis": [0, 0, 1]}


@pytest.mark.parametrize(("vector", "reason"), BAD_VECTORS, ids=BAD_IDS)
@pytest.mark.parametrize("field", ["center", "axis"])
def test_bad_feature_vector_is_named(tmp_path, capsys, field, vector, reason):
    hole_b = _hole("feat.b", [0, 0, 5])
    hole_b[field] = vector
    spatial = {"objects": [], "features": [_hole("feat.a", [0, 0, 0]), hole_b]}
    checks = [{"id": "align", "type": "feature_alignment", "features": [{"id": "feat.a"}, {"id": "feat.b"}]}]
    record = _evaluate(tmp_path, spatial, checks, capsys)["align"]
    assert record["status"] == "fail"
    assert f"feature 'feat.b' {field} must be 3 finite numbers" in record["error"]
    assert reason in record["error"]


@pytest.mark.parametrize("vector", [[True, 0, 0], ["0", "0", "0"]], ids=["bool", "strings"])
def test_bad_vector_is_named_when_no_pair_is_measured(tmp_path, capsys, vector):
    """Both selectors match one feature, so no pair reaches the alignment math."""

    spatial = {"objects": [], "features": [_hole("feat.a", vector)]}
    checks = [{"id": "align", "type": "feature_alignment", "features": [{"id": "feat.a"}, {"kind": "cylindrical_hole"}]}]
    record = _evaluate(tmp_path, spatial, checks, capsys)["align"]
    assert record["status"] == "fail"
    assert "feature 'feat.a' center must be 3 finite numbers" in record["error"]


@pytest.mark.parametrize("vector", [None, "missing"], ids=["null", "missing"])
def test_absent_axis_still_reports_no_usable_axis(tmp_path, capsys, vector):
    hole_b = _hole("feat.b", [0, 0, 5])
    if vector == "missing":
        del hole_b["axis"]
    else:
        hole_b["axis"] = vector
    spatial = {"objects": [], "features": [_hole("feat.a", [0, 0, 0]), hole_b]}
    checks = [{"id": "align", "type": "feature_alignment", "features": [{"id": "feat.a"}, {"id": "feat.b"}]}]
    record = _evaluate(tmp_path, spatial, checks, capsys)["align"]
    assert record["status"] == "fail"
    assert "feature 'feat.b' has no usable 'axis'" in record["error"]


# --- bounding boxes read by clearance and interference -----------------------


def _box(label: str, low: list, high: list) -> dict:
    return {"label": label, "bbox": {"min": low, "max": high}}


@pytest.mark.parametrize(("vector", "reason"), BAD_VECTORS, ids=BAD_IDS)
@pytest.mark.parametrize("check_type", ["clearance", "interference"])
def test_bad_bbox_vector_is_named(tmp_path, capsys, check_type, vector, reason):
    spatial = {"objects": [_box("a", [0, 0, 0], [1, 1, 1]), _box("b", vector, [9, 9, 9])]}
    check = {"id": "c", "type": check_type, "between": ["obj.a", "obj.b"]}
    if check_type == "clearance":
        check["min"] = 1
    record = _evaluate(tmp_path, spatial, [check], capsys)["c"]
    assert record["status"] == "fail"
    assert "object 'b' bbox.min" in record["error"]
    assert reason in record["error"]


def test_valid_bbox_records_are_unchanged(tmp_path, capsys):
    spatial = {"objects": [_box("a", [0, 0, 0], [1, 1, 1]), _box("b", [4, 5, 1], [9, 9, 9])]}
    checks = [
        {"id": "gap", "type": "clearance", "between": ["obj.a", "obj.b"], "min": 1},
        {"id": "hit", "type": "interference"},
    ]
    records = _evaluate(tmp_path, spatial, checks, capsys)
    assert records["gap"]["status"] == "pass"
    assert records["gap"]["observed"] == 5.0
    assert records["hit"]["status"] == "pass"
    assert records["hit"]["pairs"] == []


# --- non-finite components (ADR 0084) ----------------------------------------


NON_FINITE = [([0, INF, 0], "[1]", "inf", "Infinity"), ([0, 0, NAN], "[2]", "nan", "NaN")]


@pytest.mark.parametrize(("vector", "index", "value", "token"), NON_FINITE, ids=["inf", "nan"])
def test_non_finite_check_vector_fails_validation(tmp_path, capsys, vector, index, value, token):
    checks = [
        {"id": "exp", "type": "center_of_mass", "expected": vector, "tolerance": 100},
        {"id": "reg", "type": "center_of_mass", "region": {"min": vector, "max": [10, 10, 10]}},
    ]
    records = _evaluate(tmp_path, COM_SPATIAL, checks, capsys)
    assert f"key 'expected'{index} must be a finite number; got {value}" in records["exp"]["error"]
    assert f"region: key 'min'{index} must be a finite number; got {value}" in records["reg"]["error"]


SPATIAL_SITES = {
    "assembly": (lambda v: {"objects": [], "assembly": {"center_of_mass": v}}, "assembly.center_of_mass"),
    "object": (
        lambda v: {"objects": [{"label": "plate", "mass_properties": {"center_of_mass": v}}]},
        "objects[0].mass_properties.center_of_mass",
    ),
    "feature": (lambda v: {"objects": [], "features": [_hole("feat.a", v)]}, "features[0].center"),
    "bbox": (lambda v: {"objects": [_box("b", v, [9, 9, 9])]}, "objects[0].bbox.min"),
}


@pytest.mark.parametrize("site", sorted(SPATIAL_SITES))
@pytest.mark.parametrize(("vector", "index", "value", "token"), NON_FINITE, ids=["inf", "nan"])
def test_non_finite_spatial_vector_is_rejected_when_read(tmp_path, capsys, site, vector, index, value, token):
    make, location = SPATIAL_SITES[site]
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(make(vector)), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(yaml.safe_dump({"checks": [{"id": "n", "type": "feature_count", "min": 0}]}))

    code = main(["evaluate", str(run_dir), "--requirements", str(requirements)])

    payload = json.loads(capsys.readouterr().out, parse_constant=_reject_constant)
    assert code == 1
    assert f"{location}{index} is {token}" in payload["message"]
    assert not (run_dir / "checks.json").exists()
