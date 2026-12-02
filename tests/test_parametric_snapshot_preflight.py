"""A ``parametric`` check on a run without ``source_snapshot.py`` fails
before it creates or deletes anything under the run directory (LOG
2026-12-01, proposal D8).

Before this fix ``evaluate._check_parametric`` cleared and recreated
``sweeps/<check id>/`` and ``parametric.run_param_set`` wrote its
``params.yaml`` before ``run_design`` found the snapshot missing: the
evaluation left an empty sweep directory behind and deleted the artifacts of
an earlier, successful sweep of the same check. ADR 0020 clears the sweep
directory so that a re-run replaces it; a check that cannot run a set has
nothing to replace it with. Kernel-free: no set ever runs.
"""

from __future__ import annotations

import json
from pathlib import Path

from cadx.evaluate import evaluate_run, sweep_run


_CHECKS = [
    {
        "id": "stack",
        "type": "parametric",
        "params": [{"width": 10}, {"width": 12}],
        "checks": [{"id": "w", "type": "dimension", "target": "obj.plate.bbox.size.x", "min": 1}],
    },
    {"id": "plate", "type": "dimension", "target": "obj.plate.bbox.size.x", "equals": 10},
]
_PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [10, 10, 1], "size": [10, 10, 1]}}


def _run_dir(tmp_path: Path) -> tuple[Path, Path]:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps({"objects": [_PLATE]}), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": _CHECKS}), encoding="utf-8")
    return run_dir, requirements


def _missing(run_dir: Path) -> str:
    return f"could not evaluate check (DesignFileError): design file not found: {run_dir / 'source_snapshot.py'}"


def test_evaluate_fails_the_check_alone_and_creates_no_sweep_directory(tmp_path):
    run_dir, requirements = _run_dir(tmp_path)

    evaluate_run(run_dir, requirements)

    records = {r["id"]: r for r in json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]}
    assert records["stack"]["status"] == "fail"
    assert records["stack"]["error"] == _missing(run_dir)
    assert records["plate"]["status"] == "pass"
    assert not (run_dir / "sweeps").exists()


def test_sweep_creates_no_sweep_directory(tmp_path):
    run_dir, requirements = _run_dir(tmp_path)

    payload = sweep_run(run_dir, requirements)

    [record] = payload["sweeps"]
    assert record["error"] == _missing(run_dir)
    assert not (run_dir / "sweeps").exists()


def test_an_earlier_sweep_of_the_same_check_survives(tmp_path):
    run_dir, requirements = _run_dir(tmp_path)
    earlier = run_dir / "sweeps" / "stack" / "0001"
    earlier.mkdir(parents=True)
    (earlier / "spatial.json").write_text("{}", encoding="utf-8")
    before = sorted(str(p.relative_to(run_dir)) for p in (run_dir / "sweeps").rglob("*"))

    sweep_run(run_dir, requirements)

    after = sorted(str(p.relative_to(run_dir)) for p in (run_dir / "sweeps").rglob("*"))
    assert after == before
