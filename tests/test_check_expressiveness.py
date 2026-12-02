"""ADR 0059: interference states its method, feature checks take ranges and
selectors, and bend checks scope to one part.

Kernel-free and in-process: synthetic run directories carry ``spatial.json``,
``diagnostics.json``, and ``bends.json``. The one exact-interference test
replaces ``build123d.import_step`` with a stub so no real STEP is needed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.evaluate import evaluate_run


def _box(label: str, low: list[float], high: list[float]) -> dict:
    return {
        "id": f"obj.{label}",
        "label": label,
        "bbox": {"min": low, "max": high, "size": [hi - lo for lo, hi in zip(low, high, strict=True)]},
    }


FEATURES = [
    {"id": "feat.a1", "kind": "cylindrical_hole", "diameter": 6.0, "source_object": "obj.left"},
    {"id": "feat.a2", "kind": "cylindrical_hole", "diameter": 6.2, "source_object": "obj.left"},
    {"id": "feat.b1", "kind": "cylindrical_hole", "diameter": 8.0, "source_object": "obj.right"},
    {"id": "feat.s1", "kind": "slot", "width": 5.0, "source_object": "obj.right"},
]

BENDS = [
    {"id": "bend.0", "angle": 90.0, "inside_radius": 3.0, "direction": "up", "label": "left"},
    {"id": "bend.0", "angle": 45.0, "inside_radius": 2.0, "direction": "down", "label": "right"},
    {"id": "bend.1", "angle": 45.0, "inside_radius": 2.0, "direction": "down", "label": "right"},
]


def _run_dir(tmp_path: Path, exports: list[dict] | None = None) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spatial = {
        "objects": [
            _box("left", [0, 0, 0], [10, 10, 10]),
            _box("right", [15, 0, 0], [25, 10, 10]),
            _box("flat", [30, 0, 0], [40, 10, 1]),
        ],
        "features": FEATURES,
    }
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": exports or []}), encoding="utf-8")
    (run_dir / "bends.json").write_text(json.dumps({"bends": BENDS}), encoding="utf-8")
    return run_dir


def _evaluate(tmp_path: Path, checks: list[dict], exports: list[dict] | None = None, run_dir: Path | None = None) -> dict:
    run_dir = run_dir or _run_dir(tmp_path, exports)
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    evaluate_run(run_dir, requirements)
    records = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    return {record["id"]: record for record in records}


def _step(label: str) -> dict:
    return {"label": label, "format": "step", "path": f"{label}.step"}


# --- interference method --------------------------------------------------


def test_interference_without_steps_reports_aabb_and_names_objects(tmp_path):
    record = _evaluate(tmp_path, [{"id": "i", "type": "interference", "between": ["obj.left", "obj.right"]}])["i"]

    assert record["status"] == "pass"  # separated boxes: verdict unchanged
    assert record["method"] == "aabb"
    assert record["objects_without_step"] == ["left", "right"]
    assert "STEP" in record["fallback_reason"]


def test_interference_with_one_missing_step_falls_back_for_every_pair(tmp_path):
    checks = [{"id": "i", "type": "interference", "between": ["obj.left", "obj.right"]}]
    record = _evaluate(tmp_path, checks, exports=[_step("left")])["i"]

    assert record["method"] == "aabb"
    assert record["objects_without_step"] == ["right"]


def test_interference_with_unreadable_diagnostics_says_so(tmp_path):
    run_dir = _run_dir(tmp_path)
    (run_dir / "diagnostics.json").write_text("{not json", encoding="utf-8")
    record = _evaluate(tmp_path, [{"id": "i", "type": "interference"}], run_dir=run_dir)["i"]

    assert record["method"] == "aabb"
    assert "diagnostics" in record["fallback_reason"]
    assert record["objects_without_step"] == ["left", "right", "flat"]


def test_interference_with_one_object_reports_no_pair(tmp_path):
    # A `between` of one object is an invalid check (ADR 0078), so the run
    # itself has one object.
    run_dir = _run_dir(tmp_path)
    spatial = json.loads((run_dir / "spatial.json").read_text(encoding="utf-8"))
    spatial["objects"] = spatial["objects"][:1]
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    record = _evaluate(tmp_path, [{"id": "i", "type": "interference"}], run_dir=run_dir)["i"]

    # No pair measured is a failure, not a pass (LOG 2026-12-01, D6).
    assert record["status"] == "fail"
    assert record["error"] == "interference needs two objects to compare: the run has 1 object, no pair to measure"


@pytest.mark.kernel
def test_interference_with_every_step_reports_exact(tmp_path, monkeypatch):
    build123d = pytest.importorskip("build123d")

    class _Disjoint:
        volume = 0.0

        def faces(self):
            return [object()]

        def intersect(self, other):
            return _Disjoint()

    monkeypatch.setattr(build123d, "import_step", lambda path: _Disjoint())
    checks = [{"id": "i", "type": "interference", "between": ["obj.left", "obj.right"]}]
    record = _evaluate(tmp_path, checks, exports=[_step("left"), _step("right")])["i"]

    assert record["status"] == "pass"
    assert record["method"] == "exact"
    assert "fallback_reason" not in record and "objects_without_step" not in record


# --- feature_count ---------------------------------------------------------


@pytest.mark.parametrize(
    ("clauses", "status"),
    [
        ({"equals": 3}, "pass"),
        ({"min": 3}, "pass"),
        ({"min": 4}, "fail"),
        ({"max": 3}, "pass"),
        ({"max": 2}, "fail"),
        ({"min": 1, "max": 5}, "pass"),
    ],
)
def test_feature_count_accepts_equals_min_max(tmp_path, clauses, status):
    check = {"id": "c", "type": "feature_count", "kind": "cylindrical_hole", **clauses}
    record = _evaluate(tmp_path, [check])["c"]

    assert record["status"] == status
    assert record["observed"] == 3
    assert record["expected"] == clauses.get("equals", {k: v for k, v in clauses.items()})


def test_feature_count_without_expectation_fails(tmp_path):
    record = _evaluate(tmp_path, [{"id": "c", "type": "feature_count", "kind": "slot"}])["c"]

    assert record["status"] == "fail"
    assert "equals" in record["error"] and "min" in record["error"] and "max" in record["error"]


@pytest.mark.parametrize(
    ("selector", "observed"),
    [
        ({"kind": "cylindrical_hole", "source_object": "obj.left"}, 2),
        ({"source_object": "obj.right"}, 2),
        ({"id": "feat.s1"}, 1),
        ({"kind": "chamfer"}, 0),
        (None, 4),
    ],
)
def test_feature_count_selector(tmp_path, selector, observed):
    check = {"id": "c", "type": "feature_count", "min": 0}
    if selector is not None:
        check["selector"] = selector
    record = _evaluate(tmp_path, [check])["c"]

    assert record["status"] == "pass"
    assert record["observed"] == observed


@pytest.mark.parametrize("check_type", ["feature_count", "feature_dimension"])
def test_top_level_kind_with_selector_kind_fails(tmp_path, check_type):
    check = {
        "id": "c",
        "type": check_type,
        "kind": "slot",
        "selector": {"kind": "cylindrical_hole"},
        "property": "diameter",
        "min": 0,
    }
    record = _evaluate(tmp_path, [check])["c"]

    assert record["status"] == "fail"
    assert "kind" in record["error"]


# --- feature_dimension -----------------------------------------------------


@pytest.mark.parametrize(
    ("clauses", "status"),
    [
        ({"min": 6.0, "max": 8.0}, "pass"),
        ({"max": 7.0}, "fail"),  # feat.b1 is 8.0
        ({"min": 6.1}, "fail"),  # feat.a1 is 6.0
        ({"min": 6.1, "tolerance": 0.1}, "pass"),
        ({"equals": 6.0, "tolerance": 2.0}, "pass"),
    ],
)
def test_feature_dimension_accepts_ranges_for_every_feature(tmp_path, clauses, status):
    check = {"id": "d", "type": "feature_dimension", "selector": {"kind": "cylindrical_hole"}, "property": "diameter"}
    record = _evaluate(tmp_path, [{**check, **clauses}])["d"]

    assert record["status"] == status
    assert record["observed"] == [6.0, 6.2, 8.0]


def test_feature_dimension_scopes_by_source_object_and_top_level_kind(tmp_path):
    check = {
        "id": "d",
        "type": "feature_dimension",
        "kind": "cylindrical_hole",
        "selector": {"source_object": "obj.left"},
        "property": "diameter",
        "max": 6.2,
    }
    record = _evaluate(tmp_path, [check])["d"]

    assert record["status"] == "pass"
    assert record["observed"] == [6.0, 6.2]
    assert record["expected"] == {"max": 6.2}


def test_feature_dimension_without_expectation_fails(tmp_path):
    check = {"id": "d", "type": "feature_dimension", "selector": {"kind": "slot"}, "property": "width"}
    record = _evaluate(tmp_path, [check])["d"]

    assert record["status"] == "fail"
    assert "equals" in record["error"] and "min" in record["error"] and "max" in record["error"]


def test_feature_dimension_empty_selection_fails(tmp_path):
    check = {"id": "d", "type": "feature_dimension", "selector": {"kind": "chamfer"}, "property": "width", "min": 0}
    record = _evaluate(tmp_path, [check])["d"]

    assert record["status"] == "fail"
    assert record["observed"] == []


# --- bend scope ------------------------------------------------------------


@pytest.mark.parametrize(
    ("clauses", "status", "count"),
    [
        ({"object": "obj.right", "count": 2}, "pass", 2),
        ({"object": "obj.left", "count": 1, "angle": 90, "direction": "up"}, "pass", 1),
        ({"object": "obj.left", "angle": 45}, "fail", 1),  # only obj.right has 45
        ({"object": "obj.right", "inside_radius": 3}, "fail", 2),
        ({"object": "obj.flat", "count": 0}, "pass", 0),  # known part, no bends
        ({"count": 3, "angle": 45}, "pass", 3),  # unscoped: unchanged
    ],
)
def test_bend_object_scopes_every_clause(tmp_path, clauses, status, count):
    record = _evaluate(tmp_path, [{"id": "b", "type": "bend", **clauses}])["b"]

    assert record["status"] == status
    assert record["observed"]["count"] == count
    if "object" in clauses:
        label = clauses["object"].split(".", 1)[1]
        assert all(row["label"] == label for row in record["observed"]["bends"])
        assert record["object"] == clauses["object"]


@pytest.mark.parametrize("ref", ["obj.nope", "right"])
def test_bend_unknown_object_fails_with_error(tmp_path, ref):
    record = _evaluate(tmp_path, [{"id": "b", "type": "bend", "object": ref, "count": 0}])["b"]

    assert record["status"] == "fail"
    assert ref in record["error"]
