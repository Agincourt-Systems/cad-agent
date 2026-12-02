"""A check whose own arithmetic overflows fails alone (ADR 0084).

Inputs are finite, so validation and ``read_json`` accept them, but a
distance between coordinates near the float limit is infinite. The strict
writer refuses a record holding infinity; without a guard at the check
boundary that refusal lost every other check's result along with
``checks.json``. Kernel-free: bounding-box clearance on a hand-written
``spatial.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

from cadx.cli import main


def _box(label: str, x: float) -> dict:
    return {
        "id": f"obj.{label}",
        "label": label,
        "bbox": {"min": [x, 0.0, 0.0], "max": [x, 1.0, 1.0], "size": [0.0, 1.0, 1.0]},
        "topology": {"faces": 6, "edges": 12},
    }


def _strict(text: str) -> dict:
    def refuse(constant: str) -> float:
        raise AssertionError(f"not strict JSON: {constant}")

    return json.loads(text, parse_constant=refuse)


def _evaluate(tmp_path: Path, capsys, checks: list[dict]) -> tuple[int, dict, dict]:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spatial = {"units": "mm", "objects": [_box("left", -1e308), _box("right", 1e308), _box("near", 5.0)], "features": []}
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.json"
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")

    code = main(["evaluate", str(run_dir), "--requirements", str(requirements)])

    captured = capsys.readouterr()
    assert captured.err == ""
    return code, _strict(captured.out), _strict((run_dir / "checks.json").read_text(encoding="utf-8"))


OVERFLOW = {"id": "far", "type": "clearance", "between": ["obj.left", "obj.right"], "min": 1.0}
SOUND = {"id": "width", "type": "dimension", "target": "obj.near.bbox.size.y", "equals": 1.0}


def test_overflowing_check_fails_alone_and_the_others_are_recorded(tmp_path, capsys):
    code, payload, checks = _evaluate(tmp_path, capsys, [OVERFLOW, SOUND])

    assert code == 1
    assert payload["status"] == "fail"
    assert payload["failed"] == ["far"]
    records = {record["id"]: record for record in checks["checks"]}
    assert records["width"]["status"] == "pass"
    assert records["far"]["status"] == "fail"
    assert records["far"]["type"] == "clearance"
    assert "observed" in records["far"]["error"]
    assert "inf" in records["far"]["error"]
    # The non-finite value itself is not recorded anywhere.
    assert "observed" not in records["far"]


def test_other_failing_checks_beside_an_overflow_are_recorded_too(tmp_path, capsys):
    # Sub-checks of a parametric set pass through the same boundary, but a set
    # needs the kernel-free run to have a source snapshot, which this one
    # lacks; the parametric check fails for that reason and is still recorded.
    sweep = {"id": "sweep", "type": "parametric", "params": [{"w": 1}], "checks": [dict(OVERFLOW, id="far_in_set")]}
    code, payload, checks = _evaluate(tmp_path, capsys, [sweep, OVERFLOW, SOUND])

    assert code == 1
    assert sorted(payload["failed"]) == ["far", "sweep"]
    assert {record["id"]: record["status"] for record in checks["checks"]}["width"] == "pass"
