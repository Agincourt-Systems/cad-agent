"""An ``interference`` check with no pair to measure fails (LOG 2026-12-01,
proposal D6; the rule of ADR 0078 decision 6, applied to the run).

Without ``between`` the check ranges over every object of the run. On a run
with fewer than two objects it used to pass with a ``fallback_reason``, a
gate that measured nothing reporting a pass. A ``between`` of two or more
names cannot reach that state: validation rejects a shorter list and an
unpublished name is already an error. Kernel-free.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.evaluate import evaluate_run


def _box(label: str, x: float) -> dict:
    return {"id": f"obj.{label}", "label": label, "bbox": {"min": [x, 0, 0], "max": [x + 10, 10, 10]}}


def _evaluate(tmp_path: Path, objects: list[dict], check: dict) -> dict:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps({"objects": objects, "features": []}), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": [check]}), encoding="utf-8")
    payload = evaluate_run(run_dir, requirements)
    record = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"][0]
    return {"payload": payload, "record": record}


@pytest.mark.parametrize(
    ("objects", "shown"), [([], "0 objects"), ([_box("only", 0)], "1 object")], ids=["none", "one"]
)
def test_interference_over_every_object_of_a_run_without_a_pair_fails(tmp_path, objects, shown):
    result = _evaluate(tmp_path, objects, {"id": "i", "type": "interference"})
    record = result["record"]

    assert record["status"] == "fail"
    assert record["error"] == f"interference needs two objects to compare: the run has {shown}, no pair to measure"
    assert record["pairs"] == [] and record["overlaps"] == []
    assert result["payload"]["status"] == "fail"


def test_interference_over_two_disjoint_objects_still_passes(tmp_path):
    record = _evaluate(tmp_path, [_box("a", 0), _box("b", 20)], {"id": "i", "type": "interference"})["record"]

    assert record["status"] == "pass"
    assert record["method"] == "aabb"
    assert "error" not in record


def test_interference_between_a_missing_object_is_already_an_error(tmp_path):
    """Two names, one object published: the missing name fails the check."""

    check = {"id": "i", "type": "interference", "between": ["obj.a", "obj.b"]}
    record = _evaluate(tmp_path, [_box("a", 0)], check)["record"]

    assert record["status"] == "fail"
    assert record["error"] == "no object 'obj.b'"
