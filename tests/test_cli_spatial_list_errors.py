"""The CLI reports a ``spatial.json`` whose object or feature list is not a
list as a named JSON error: exit 1 and no traceback (the ADR 0061
convention). The readers raise ``SpatialFactsError`` (LOG 2026-12-01, C6);
this pins the seam between them and ``cadx.cli.main``, which printed a
traceback for any exception class it did not name. ``compare`` reports the
same fault itself, with its own exit code, and is tested with it.

Kernel-free: each run names an STL export that is never opened, because the
readers check the lists first. (``shots`` on a run with no export has nothing
to shoot and does not read ``spatial.json`` at all.)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.cli import main


PLATE = {
    "id": "obj.plate",
    "label": "plate",
    "bbox": {"min": [0, 0, 0], "max": [40, 40, 2], "size": [40, 40, 2]},
    "topology": {"faces": 6, "edges": 12},
}


def _run_dir(tmp_path: Path, spatial: dict) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    diagnostics = {"status": "ok", "exports": [{"format": "stl", "label": "plate", "path": "plate.stl"}]}
    (run_dir / "diagnostics.json").write_text(json.dumps(diagnostics), encoding="utf-8")
    return run_dir


@pytest.mark.parametrize("command", ["bom", "render", "shots"])
@pytest.mark.parametrize(
    ("spatial", "message"),
    [
        ({"objects": None, "features": []}, "spatial.json has no object list: 'objects' is null"),
        ({"objects": "plate", "features": []}, "spatial.json has no object list: 'objects' is str"),
    ],
    ids=["null", "string"],
)
def test_bad_object_list_is_a_json_error_without_traceback(tmp_path, capsys, command, spatial, message):
    run_dir = _run_dir(tmp_path, spatial)
    before = sorted(path.name for path in run_dir.iterdir())

    code = main([command, str(run_dir)])

    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.out) == {"status": "error", "message": message}
    assert captured.err == ""
    assert sorted(path.name for path in run_dir.iterdir()) == before


@pytest.mark.parametrize("command", ["bom", "render"])
def test_bad_feature_list_is_a_json_error_without_traceback(tmp_path, capsys, command):
    run_dir = _run_dir(tmp_path, {"objects": [PLATE], "features": None})

    code = main([command, str(run_dir)])

    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.out) == {
        "status": "error",
        "message": "spatial.json has no feature list: 'features' is null",
    }
    assert captured.err == ""
