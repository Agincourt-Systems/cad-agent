"""ADR 0066: a detected feature that confirms a publication adds the facts the
publication does not state.

Before ADR 0066 the confirming detection was dropped with its ``axis`` and
``through``, so ``feature_alignment`` failed on the ``cadx init`` starter's
holes ("has no usable 'axis'") although detection had measured the axis. The
merge tests are kernel-free; the starter test runs the real CLI.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.inspector import _merge_features


def _published_hole(**extra):
    return {"id": "feat.mount", "kind": "cylindrical_hole", "diameter": 6, "center": [-30, 0, 2], **extra}


def _detected_hole(**extra):
    return {
        "id": "feat.auto_plate_cylindrical_hole_1",
        "kind": "cylindrical_hole",
        "source_object": "obj.plate",
        "center": [-30.0, 0.0, 2.0],
        "axis": [0.0, 0.0, 1.0],
        "diameter": 6.0,
        "through": True,
        "convex": False,
        "detected": True,
        **extra,
    }


def test_confirmed_publication_gains_missing_detected_facts():
    [merged] = _merge_features([_published_hole()], [_detected_hole()])

    assert merged["id"] == "feat.mount"
    assert merged["axis"] == [0.0, 0.0, 1.0]
    assert merged["through"] is True
    assert merged["convex"] is False
    assert merged["detected_fields"] == ["axis", "convex", "through"]
    assert merged["confirmed_by_detection"] is True
    # Provenance and identity stay the publication's own.
    assert "detected" not in merged
    assert "source_object" not in merged
    assert merged["kind"] == "cylindrical_hole"


def test_explicit_values_always_win():
    published = _published_hole(axis=[0, 0, -1], through=False, source_object="obj.plate")

    [merged] = _merge_features([published], [_detected_hole(depth=4.0)])

    assert merged["axis"] == [0, 0, -1]
    assert merged["through"] is False
    assert merged["diameter"] == 6
    assert merged["center"] == [-30, 0, 2]
    assert merged["depth"] == 4.0
    assert merged["detected_fields"] == ["convex", "depth"]


def test_confirmation_with_nothing_to_add_has_no_detected_fields():
    published = _published_hole(axis=[0, 0, 1], through=True, convex=False)

    [merged] = _merge_features([published], [_detected_hole()])

    assert merged == {**published, "confirmed_by_detection": True}


def test_unconfirmed_publication_is_unchanged():
    published = _published_hole(center=[0, 5, 0])
    stated = copy.deepcopy(published)

    merged = _merge_features([published], [_detected_hole()])

    assert merged[0] == stated
    assert merged[1]["detected"] is True  # the unmatched detection passes through


def test_added_facts_do_not_change_which_detections_match():
    """An unsourced publication with no diameter matches two coaxial holes on
    stacked plates (axial position is ignored). Both are absorbed, as before
    ADR 0066; the first detection's diameter must not make the second one
    fail the size comparison and reappear as a separate feature."""

    published = {"id": "feat.bolt", "kind": "cylindrical_hole", "center": [0, 0, 0]}
    top = _detected_hole(center=[0.0, 0.0, 6.0], diameter=6.0, source_object="obj.top")
    bottom = _detected_hole(center=[0.0, 0.0, 2.0], diameter=8.0, source_object="obj.bottom", depth=3.0)

    merged = _merge_features([published], [top, bottom])

    assert len(merged) == 1
    assert merged[0]["diameter"] == 6.0  # the first confirming detection fills it
    assert merged[0]["depth"] == 3.0  # a later one fills only what is still missing
    assert merged[0]["detected_fields"] == ["axis", "convex", "depth", "diameter", "through"]


def test_folded_sheet_redetection_adds_no_facts():
    """ADR 0051 suppresses a folded-frame re-detection by radius only; its axis
    is in the folded frame, so none of its facts may reach the flat-frame
    publication."""

    bend = {"id": "feat.bracket_bend_0", "kind": "bend", "source_object": "obj.bracket", "center": [20, 0, 0]}
    authored = {
        "id": "feat.bracket_hole_0",
        "kind": "cylindrical_hole",
        "source_object": "obj.bracket",
        "diameter": 3.0,
        "center": [45.0, 0.0, 0.0],
    }
    folded = _detected_hole(source_object="obj.bracket", diameter=3.0, center=[24.0, -15.0, 30.0], axis=[1.0, 0.0, 0.0])

    merged = _merge_features([bend, authored], [folded])

    [hole] = [feature for feature in merged if feature["kind"] == "cylindrical_hole"]
    assert hole["confirmed_by_detection"] is True
    assert "axis" not in hole
    assert "detected_fields" not in hole


def _run_cadx(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=tmp_path, env=env, text=True, capture_output=True, check=False
    )


def _stdout_json(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.kernel
def test_starter_holes_get_an_axis_and_feature_alignment_evaluates(tmp_path):
    pytest.importorskip("build123d")

    _stdout_json(_run_cadx(tmp_path, "init"))
    payload = _stdout_json(_run_cadx(tmp_path, "run", "design.py", "--params", "params.yaml"))
    run_dir = tmp_path / payload["artifact_dir"]
    spatial = json.loads((run_dir / "spatial.json").read_text(encoding="utf-8"))
    holes = {feature["id"]: feature for feature in spatial["features"] if feature["kind"] == "cylindrical_hole"}

    assert set(holes) == {"feat.mount_hole_left", "feat.mount_hole_right"}
    for hole in holes.values():
        assert abs(hole["axis"][2]) == pytest.approx(1.0)
        assert hole["through"] is True
        assert "axis" in hole["detected_fields"]

    (tmp_path / "align.yaml").write_text(
        """
units: mm
checks:
  - id: starter_alignment
    type: feature_alignment
    features:
      - {id: feat.mount_hole_left}
      - {id: feat.mount_hole_right}
    tolerance: 0.1
""",
        encoding="utf-8",
    )
    # The holes are parallel but not coaxial, so the check fails and
    # `cadx evaluate` exits 1 (ADR 0061); the point here is that it measured.
    evaluated = _run_cadx(tmp_path, "evaluate", str(run_dir), "--requirements", "align.yaml")
    assert evaluated.returncode == 1, evaluated.stderr
    assert json.loads(evaluated.stdout)["status"] == "fail"
    checks = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))
    [record] = [check for check in checks["checks"] if check["id"] == "starter_alignment"]

    # The check measured the two parallel holes 60 mm apart instead of
    # stopping at a missing axis.
    assert "error" not in record
    assert record["axis_angle_deg"] == pytest.approx(0.0, abs=1e-6)
    assert record["axis_offset"] == pytest.approx(60.0, abs=1e-3)
    assert record["status"] == "fail"
