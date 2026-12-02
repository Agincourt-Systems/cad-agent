"""A render that produces nothing for a view removes that view's file.

Before this fix, a view or section whose projection came back empty (the
section plane misses the part, or every projected shape is empty) was left
out of the manifest but its SVG from an earlier render of the same run stayed
in ``views/``, where it looked like a current output. ADR 0063 already
removed the file when the producer raised; these tests cover the producer
that returns "nothing written" without raising.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.kernel
pytest.importorskip("build123d")

import build123d  # noqa: E402

from cadx import cli, renderer  # noqa: E402

_STALE = "<svg>stale</svg>"


def _build_run(project: Path, solid: str) -> Path:
    (project / "design.py").write_text(
        f"""
from build123d import Box, Pos
from cadx import publish


def build(params):
    publish("block", {solid}, role="final")
""",
        encoding="utf-8",
    )
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", str(project / "design.py")],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return project / json.loads(result.stdout)["artifact_dir"]


@pytest.fixture(scope="module")
def raised_run(tmp_path_factory) -> Path:
    """A block 50 mm above the XY plane: the XY section cuts nothing."""

    return _build_run(tmp_path_factory.mktemp("raised"), "Pos(0, 0, 50) * Box(30, 20, 10)")


@pytest.fixture(scope="module")
def centred_run(tmp_path_factory) -> Path:
    return _build_run(tmp_path_factory.mktemp("centred"), "Box(30, 20, 10)")


def _seed(run_dir: Path, *names: str) -> dict[str, Path]:
    views = run_dir / "views"
    views.mkdir(parents=True, exist_ok=True)
    paths = {name: views / name for name in names}
    for path in paths.values():
        path.write_text(_STALE, encoding="utf-8")
    return paths


def _render(capsys, run_dir: Path) -> tuple[int, dict, dict]:
    code = cli.main(["render", str(run_dir)])
    payload = json.loads(capsys.readouterr().out)
    manifest = json.loads((run_dir / "views" / "render_manifest.json").read_text(encoding="utf-8"))
    return code, payload, manifest


def test_section_that_cuts_nothing_removes_its_stale_svg(raised_run, capsys):
    seeded = _seed(raised_run, "section_xy.svg", "section_xz.svg")

    code, payload, manifest = _render(capsys, raised_run)

    assert code == 0
    assert payload["status"] == "ok"
    assert not seeded["section_xy.svg"].exists()
    # The other sections are real outputs of this render, rewritten.
    assert seeded["section_xz.svg"].read_text(encoding="utf-8") != _STALE
    assert [section["name"] for section in manifest["sections"]] == ["section_xz", "section_yz"]
    assert str(seeded["section_xy.svg"]) not in payload["views"]
    # Nothing failed: an empty cut is a result, not a render_view_failed.
    assert not [warning for warning in payload["warnings"] if warning["type"] == "render_view_failed"]


def test_view_whose_projection_is_empty_removes_only_its_stale_svg(centred_run, tmp_path, monkeypatch, capsys):
    run_dir = tmp_path / "run"
    shutil.copytree(centred_run, run_dir)
    seeded = _seed(run_dir, "top.svg", "front.svg")
    original = renderer._write_projection_svg

    def empty_top(shape, target, origin):
        # What _write_projection_svg does for a shape with no projectable
        # geometry: write nothing and return False.
        return False if Path(target).name == "top.svg" else original(shape, target, origin)

    monkeypatch.setattr(renderer, "_write_projection_svg", empty_top)

    code, payload, manifest = _render(capsys, run_dir)

    assert code == 0
    assert not seeded["top.svg"].exists()
    assert seeded["front.svg"].read_text(encoding="utf-8") != _STALE
    assert [view["name"] for view in manifest["views"]] == ["iso", "front", "right"]
    assert str(seeded["top.svg"]) not in payload["views"]
    assert manifest["status"] == "ok"


def test_unreadable_step_removes_every_stale_svg(centred_run, tmp_path, monkeypatch, capsys):
    """An import failure produces no view at all, so no SVG from an earlier
    render may remain; the shaded raster comes from the STL and stays."""

    run_dir = tmp_path / "run"
    shutil.copytree(centred_run, run_dir)
    names = [f"{name}.svg" for name in (*renderer.VIEWPORTS, *renderer.SECTION_VIEWPORTS)]
    seeded = _seed(run_dir, *names, "notes.svg")

    def broken_import(path):
        raise ValueError("forced unreadable STEP")

    monkeypatch.setattr(build123d, "import_step", broken_import)

    code, payload, manifest = _render(capsys, run_dir)

    assert code == 0
    assert [warning["type"] for warning in payload["warnings"]] == ["render_step_failed"]
    for name in names:
        assert not seeded[name].exists(), name
    assert seeded["notes.svg"].exists()  # not a render output: left alone
    assert manifest["views"] == [] and manifest["sections"] == []
    assert (run_dir / "views" / "shaded_iso.png").exists()
