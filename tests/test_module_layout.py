"""ADR 0067: importing any cadx submodule leaves the public authoring API intact.

A submodule import binds the submodule as an attribute of the package. When a
submodule shares a name with a function re-exported from ``cadx/__init__.py``
(the old ``cadx/publish.py``), the import replaces that function, and
``from cadx import publish`` in a design returns a module. These tests import
every submodule first, so the result does not depend on test order.

ADR 0076: the modules split from ``evaluate.py`` import alone, and the names
other code imports from ``cadx.evaluate`` still evaluate a run.
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

import cadx
import cadx.registry


def _import_every_submodule() -> list[str]:
    names = [info.name for info in pkgutil.iter_modules(cadx.__path__)]
    for name in names:
        importlib.import_module(f"cadx.{name}")
    return names


def test_public_api_survives_every_submodule_import():
    imported = _import_every_submodule()
    assert imported, "cadx has submodules to import"

    for name in cadx.__all__:
        value = getattr(cadx, name)
        assert inspect.isfunction(value), f"cadx.{name} is {value!r} after submodule imports"
        assert value is getattr(cadx.registry, name)


def test_design_import_of_publish_still_publishes_after_export_module_import():
    _import_every_submodule()

    namespace: dict = {}
    exec("from cadx import publish", namespace)
    publish = namespace["publish"]
    assert publish is cadx.registry.publish

    cadx.registry.clear_registry()
    try:
        publish("plate", {"bbox": {"min": [0, 0, 0], "max": [10, 5, 2]}})
        labels = [entry["label"] for entry in cadx.registry.snapshot_registry()["published"]]
        assert labels == ["plate"]
    finally:
        cadx.registry.clear_registry()


# The modules evaluate.py was split into (ADR 0076).
EVALUATOR_MODULES = [
    "check_refs",
    "requirements",
    "object_checks",
    "feature_checks",
    "mass_checks",
    "view_cone",
    "parametric",
    "evaluate",
]

_SRC = str(Path(__file__).resolve().parents[1] / "src")


def _fresh_python(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run ``code`` in a new interpreter, so no module is already imported."""

    path = os.pathsep.join(filter(None, [_SRC, os.environ.get("PYTHONPATH")]))
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": path},
        timeout=60,
    )


@pytest.mark.parametrize("module", EVALUATOR_MODULES)
def test_each_evaluator_module_imports_alone(module):
    """No module depends on another having been imported first, and no
    import cycle runs through evaluate.py."""

    result = _fresh_python(f"import cadx.{module}")

    assert result.returncode == 0, result.stderr


# Uses only the names cli.py, loop.py, and the tests import from cadx.evaluate.
# ADR 0078 removed UnsupportedCheckType: a sub-check of unknown type now fails
# its parametric check, and the validator in cadx.requirements says why.
_PUBLIC_NAMES_SCRIPT = """
import json, sys
from pathlib import Path
from cadx.evaluate import SpatialFactsError, evaluate_run, load_checks, sweep_run

run_dir, requirements = Path(sys.argv[1]), Path(sys.argv[2])
out = {"loaded": [check["id"] for check in load_checks(requirements)]}
out["evaluate"] = evaluate_run(run_dir, requirements)
out["records"] = json.loads((run_dir / "checks.json").read_text())["checks"]
try:
    sweep_run(run_dir, requirements)
except ValueError as exc:
    out["sweep_error"] = str(exc)
unknown = requirements.with_name("unknown.yaml")
nested = {"id": "s", "type": "no_such_type"}
unknown.write_text(json.dumps({"checks": [{"id": "p", "type": "parametric", "params": [{}], "checks": [nested]}]}))
evaluate_run(run_dir, unknown)
out["unsupported"] = json.loads((run_dir / "checks.json").read_text())["checks"][0]["error"]
out["spatial_facts_error"] = SpatialFactsError.__mro__[1].__name__
print(json.dumps(out))
"""


def test_cadx_evaluate_public_names_evaluate_a_run(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    plate = {"label": "plate", "bbox": {"min": [0, 0, 0], "max": [10, 4, 2], "size": [10, 4, 2]}}
    (run_dir / "spatial.json").write_text(json.dumps({"objects": [plate], "features": None}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    checks = [
        {"id": "width", "type": "dimension", "target": "obj.plate.bbox.size.x", "equals": 10},
        {"id": "holes", "type": "feature_count", "kind": "cylindrical_hole", "equals": 1},
    ]
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")

    result = _fresh_python(_PUBLIC_NAMES_SCRIPT, str(run_dir), str(requirements))

    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["loaded"] == ["width", "holes"]
    assert out["evaluate"]["status"] == "fail"
    assert out["evaluate"]["failed"] == ["holes"]
    records = {record["id"]: record for record in out["records"]}
    assert records["width"]["status"] == "pass"
    assert records["width"]["observed"] == 10
    # The evaluator's boundary recognizes SpatialFactsError and keeps its own
    # message instead of the generic "could not evaluate check" prefix.
    assert records["holes"]["error"] == "spatial.json has no feature list: 'features' is null"
    assert "defines no parametric checks" in out["sweep_error"]
    assert out["unsupported"].startswith("checks[0] ('s'): unknown check type 'no_such_type'; known types: ")
    # Not a ValueError: the reference resolvers catch ValueError, and this
    # error must pass through them to the boundary.
    assert out["spatial_facts_error"] == "Exception"
