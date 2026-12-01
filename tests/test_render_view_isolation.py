"""ADR 0063: each render output is produced inside its own guard.

One projection failure must cost that one output and a ``render_view_failed``
warning, not the whole render. Failures are forced by monkeypatching the
producer for one view; ``cadx render`` / ``cadx shots`` run in-process through
``cli.main`` so the patches apply and the exit status is observable.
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

from cadx import cli, renderer  # noqa: E402


@pytest.fixture(scope="module")
def built_run(tmp_path_factory) -> Path:
    """One real single-part run (STEP + STL exports), built once per module."""

    project = tmp_path_factory.mktemp("isolation_project")
    (project / "design.py").write_text(
        """
from build123d import Box
from cadx import publish


def build(params):
    publish("block", Box(30, 20, 10), role="final")
""",
        encoding="utf-8",
    )
    (project / "params.yaml").write_text("{}\n", encoding="utf-8")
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
    payload = json.loads(result.stdout)
    assert payload["status"] == "ok", payload
    return project / payload["artifact_dir"]


@pytest.fixture
def run_dir(built_run, tmp_path) -> Path:
    """A private copy of the built run, so each test starts with no views."""

    copy = tmp_path / "run"
    shutil.copytree(built_run, copy)
    shutil.rmtree(copy / "views", ignore_errors=True)
    return copy


def cli_json(capsys, *args: str) -> tuple[int, dict]:
    code = cli.main(list(args))
    return code, json.loads(capsys.readouterr().out)


def failures(warnings: list[dict]) -> list[dict]:
    return [warning for warning in warnings if warning["type"] == "render_view_failed"]


def fail_for(monkeypatch, attribute: str, should_fail) -> None:
    """Make ``renderer.<attribute>`` raise when ``should_fail(args)`` is true."""

    original = getattr(renderer, attribute)

    def patched(*args, **kwargs):
        if should_fail(args, kwargs):
            raise RuntimeError(f"forced {attribute} failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(renderer, attribute, patched)


def test_one_svg_view_failure_keeps_the_other_views(run_dir, monkeypatch, capsys):
    fail_for(monkeypatch, "_write_projection_svg", lambda args, kw: Path(args[1]).name == "top.svg")

    code, payload = cli_json(capsys, "render", str(run_dir))

    assert code == 0
    assert payload["status"] == "ok"
    views = run_dir / "views"
    assert not (views / "top.svg").exists()
    for name in ("iso", "front", "right", "section_xy", "section_xz", "section_yz"):
        assert (views / f"{name}.svg").exists(), name
    assert (views / "shaded_iso.png").exists()
    [warning] = failures(payload["warnings"])
    assert warning["kind"] == "view"
    assert warning["view"] == "top"
    assert warning["exception"] == "RuntimeError"
    assert "forced" in warning["message"]
    manifest = json.loads((views / "render_manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "ok"
    assert [view["name"] for view in manifest["views"]] == ["iso", "front", "right"]
    assert failures(manifest["warnings"]) == [warning]


def test_one_section_cut_failure_keeps_the_other_sections(run_dir, monkeypatch, capsys):
    from build123d import Plane

    fail_for(monkeypatch, "_plane_section", lambda args, kw: args[1] == Plane.XZ)

    code, payload = cli_json(capsys, "render", str(run_dir))

    assert code == 0
    manifest = json.loads((run_dir / "views" / "render_manifest.json").read_text(encoding="utf-8"))
    assert [section["name"] for section in manifest["sections"]] == ["section_xy", "section_yz"]
    assert len(manifest["views"]) == 4
    [warning] = failures(payload["warnings"])
    assert (warning["kind"], warning["view"]) == ("section", "section_xz")


def test_raster_failure_keeps_svg_views_and_contact_sheet(run_dir, monkeypatch, capsys):
    fail_for(monkeypatch, "_render_shaded", lambda args, kw: True)

    code, payload = cli_json(capsys, "render", str(run_dir))

    assert code == 0
    manifest = json.loads((run_dir / "views" / "render_manifest.json").read_text(encoding="utf-8"))
    assert manifest["rasters"] == []
    assert len(manifest["views"]) == 4
    assert (run_dir / "views" / "contact.png").exists()
    assert all(panel["source"] is None for panel in manifest["contact_panels"])
    [warning] = failures(payload["warnings"])
    assert (warning["kind"], warning["view"]) == ("raster", "shaded_iso")


def test_failed_view_removes_stale_file_from_earlier_render(run_dir, monkeypatch, capsys):
    stale = run_dir / "views" / "front.svg"
    stale.parent.mkdir(parents=True)
    stale.write_text("<svg>stale</svg>", encoding="utf-8")
    fail_for(monkeypatch, "_write_projection_svg", lambda args, kw: Path(args[1]).name == "front.svg")

    code, _payload = cli_json(capsys, "render", str(run_dir))

    assert code == 0
    assert not stale.exists()


def test_render_fails_when_every_output_fails(run_dir, monkeypatch, capsys):
    fail_for(monkeypatch, "_write_projection_svg", lambda args, kw: True)
    fail_for(monkeypatch, "_render_shaded", lambda args, kw: True)

    code, payload = cli_json(capsys, "render", str(run_dir))

    assert code == 1
    assert payload["status"] == "error"
    assert "message" in payload
    # 4 views + 3 sections + 1 raster, each reported once.
    assert len(failures(payload["warnings"])) == 8
    manifest = json.loads((run_dir / "views" / "render_manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "error"
    assert (run_dir / "views" / "contact.png").exists()


def test_one_shot_failure_keeps_the_other_shots(run_dir, monkeypatch, capsys):
    side = renderer.SHADED_CAMERAS["side"]
    fail_for(monkeypatch, "_render_shaded", lambda args, kw: kw.get("project") is side)

    code, payload = cli_json(capsys, "shots", str(run_dir), "--views", "iso,side,top")

    assert code == 0
    assert payload["status"] == "ok"
    assert [shot["name"] for shot in payload["shots"]] == ["iso", "top"]
    assert (run_dir / "views" / "shaded_iso.png").exists()
    assert not (run_dir / "views" / "shaded_side.png").exists()
    [warning] = failures(payload["warnings"])
    assert (warning["kind"], warning["view"], warning["exception"]) == ("shot", "side", "RuntimeError")


def test_shots_fail_when_every_shot_fails(run_dir, monkeypatch, capsys):
    fail_for(monkeypatch, "_render_shaded", lambda args, kw: True)

    code, payload = cli_json(capsys, "shots", str(run_dir), "--views", "iso,top")

    assert code == 1
    assert payload["status"] == "error"
    assert "message" in payload
    assert payload["shots"] == []
    assert len(failures(payload["warnings"])) == 2
