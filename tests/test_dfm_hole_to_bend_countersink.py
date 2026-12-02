"""ADR 0083: ``hole_to_bend`` measures a countersunk hole at its countersink's
surface diameter, as ``hole_to_edge`` and ``min_web`` do since ADR 0079.

A 4 mm bore countersunk to 8 mm, centred 7 mm from a bend line, has 5 mm from
the bore wall to the line but 3 mm from the countersink's rim. With a 4 mm
limit the bore passes and the rim does not.

All but the last test use synthetic ``spatial.json`` dictionaries and need no
kernel; the last runs a real bent bracket whose authored hole is countersunk
on the folded solid through ``cadx run`` and ``cadx evaluate``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from cadx.dfm import evaluate_manufacturability


# 40 x 40 x 2 plate; thickness axis z. The bend line runs along y at x = 20.
PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [40, 40, 2], "size": [40, 40, 2]}}
BEND = {"id": "feat.bend", "kind": "bend", "line": [[20, 0], [20, 40]], "source_object": "obj.plate"}


def _bore(feature_id: str, center: list[float], diameter: float = 4.0, **extra) -> dict:
    return {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "diameter": diameter,
        "axis": [0, 0, 1],
        "center": center,
        "source_object": "obj.plate",
        **extra,
    }


def _sink(center: list[float], major: float | None = 8.0, bore_id: str = "feat.bore") -> dict:
    sink = {
        "id": "feat.sink",
        "kind": "conical_hole",
        "diameter_minor": 4.0,
        "included_angle_deg": 90.0,
        "axis": [0, 0, 1],
        "center": center,
        "countersink_of": bore_id,
        "source_object": "obj.plate",
        "detected": True,
    }
    if major is not None:
        sink["diameter_major"] = major
    return sink


def _check(features: list[dict], minimum: float = 4.0, **extra) -> dict:
    spatial = {"objects": [PLATE], "features": features}
    return evaluate_manufacturability(
        spatial, {"id": "dfm", "rules": [{"rule": "hole_to_bend", "min": minimum}], **extra}
    )


BORE = _bore("feat.bore", [13, 20, 1])
SINK = _sink([13, 20, 1.5])
NOTE = {"feature": "feat.bore", "countersink": "feat.sink", "diameter": 8.0}
COUNTERSUNK_VIOLATION = {
    "rule": "hole_to_bend",
    "features": ["feat.bore", "feat.bend"],
    "observed": 3.0,
    "limit": 4.0,
    "countersinks": [NOTE],
    "severity": "fail",
}


def test_a_countersink_rim_inside_the_bend_limit_violates():
    result = _check([BORE, SINK, BEND])

    assert result["status"] == "fail"
    assert result["violations"] == [COUNTERSUNK_VIOLATION]


def test_a_plain_hole_record_is_unchanged():
    """Failure criterion: without a countersink the record is as before."""

    assert _check([BORE, BEND])["violations"] == []
    assert _check([BORE, BEND], minimum=6.0)["violations"] == [
        {"rule": "hole_to_bend", "features": ["feat.bore", "feat.bend"], "observed": 5.0, "limit": 6.0, "severity": "fail"}
    ]


@pytest.mark.parametrize(
    "sink", [_sink([13, 20, 1.5], major=4.0), _sink([13, 20, 1.5], major=None)], ids=["not-wider", "no-major-diameter"]
)
def test_a_cone_that_does_not_widen_the_bore_leaves_the_record_unchanged(sink):
    assert _check([BORE, sink, BEND], minimum=6.0)["violations"] == [
        {"rule": "hole_to_bend", "features": ["feat.bore", "feat.bend"], "observed": 5.0, "limit": 6.0, "severity": "fail"}
    ]


def test_the_countersink_is_found_when_the_check_excludes_detected_features():
    """``exclude_detected`` (ADR 0051) is the usual scope on a sheet part; the
    detected cone must still widen the authored hole."""

    assert _check([BORE, SINK, BEND], exclude_detected=True)["violations"] == [COUNTERSUNK_VIOLATION]


def test_the_countersink_centre_is_never_read():
    """On a sheet part the detected cone sits in the folded frame while the
    authored hole and the bend line are in the flat frame (ADR 0083 decision 4)."""

    folded_sink = _sink([99, -99, 42])

    assert _check([BORE, folded_sink, BEND])["violations"] == [COUNTERSUNK_VIOLATION]


def test_the_check_frame_does_not_change_the_rule():
    result = _check([BORE, SINK, BEND], frame="flat", blank_length=40, blank_width=40)

    assert result["violations"] == [COUNTERSUNK_VIOLATION]


def test_a_countersunk_hole_is_reported_once_per_bend():
    second = {"id": "feat.bend2", "kind": "bend", "line": [[6, 0], [6, 40]], "source_object": "obj.plate"}

    violations = _check([BORE, SINK, BEND, second])["violations"]

    assert [violation["features"] for violation in violations] == [
        ["feat.bore", "feat.bend"],
        ["feat.bore", "feat.bend2"],
    ]
    assert [violation["observed"] for violation in violations] == [3.0, 3.0]


def test_a_counterbore_wide_bore_is_measured_and_min_web_ignores_the_steps():
    """The wide bore is its own feature (ADR 0066): it violates alone, and the
    stepped-hole rule of ``min_web`` neither hides it nor pairs the steps."""

    narrow = _bore("feat.narrow", [13, 20, 1], 4.0)
    wide = _bore("feat.wide", [13, 20, 1.5], 8.0)
    spatial = {"objects": [PLATE], "features": [narrow, wide, BEND]}
    check = {
        "id": "dfm",
        "rules": [{"rule": "min_web", "min": 1.0}, {"rule": "hole_to_bend", "min": 4.0}],
    }

    assert evaluate_manufacturability(spatial, check)["violations"] == [
        {"rule": "hole_to_bend", "features": ["feat.wide", "feat.bend"], "observed": 3.0, "limit": 4.0, "severity": "fail"}
    ]


# ---------------------------------------------------------------- kernel seam


_DESIGN = """\
from dataclasses import replace

from build123d import *
from cadx import publish_sheet_metal
from cadx.sheetmetal import bend


def build(params):
    # 90 degree bend, 2 mm sheet: the bend line is at developed x = 22.26.
    # A 4 mm hole authored at developed x = 16 (bore edge 4.26 mm from the
    # line) is countersunk to 6 mm on the folded solid (rim 3.26 mm from the
    # line). The sheet-metal API has no countersink, so the cone is cut here.
    part = bend(
        20, 30, angle_deg=90, inside_radius=2, k_factor=0.44, thickness=2, width=30, direction="up",
        holes=[{"flange": 0, "u": 16, "v": 0, "diameter": 4}],
    )
    with BuildPart() as cut:
        add(part.folded)
        with Locations((16, -15, 2)):
            CounterSinkHole(radius=2, counter_sink_radius=3, counter_sink_angle=90)
    part = replace(part, folded=cut.part)
    publish_sheet_metal("bracket", part, role="final")
    return part.folded
"""

# Default limit: 2 x the 2 mm sheet thickness from the sheet metadata.
_REQUIREMENTS = {
    "checks": [
        {"id": "bend", "type": "manufacturability", "rules": [{"rule": "hole_to_bend"}]},
    ]
}


@pytest.mark.kernel
def test_a_countersunk_sheet_hole_near_a_bend_violates_at_its_rim(tmp_path):
    """Detection, the sheet-hole merge, and the rule together: the detected
    cone names the authored hole (ADR 0073 redirect) and widens it."""

    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}

    def cadx(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "cadx.cli", *args], cwd=tmp_path, env=env, text=True, capture_output=True, check=False
        )

    (tmp_path / "design.py").write_text(textwrap.dedent(_DESIGN), encoding="utf-8")
    ran = cadx("run", "design.py")
    assert ran.returncode == 0, ran.stderr
    run_dir = tmp_path / json.loads(ran.stdout)["artifact_dir"]
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps(_REQUIREMENTS), encoding="utf-8")

    evaluated = cadx("evaluate", str(run_dir), "--requirements", str(requirements))

    assert evaluated.returncode == 1, evaluated.stderr
    spatial = json.loads((run_dir / "spatial.json").read_text(encoding="utf-8"))
    [sink] = [feature for feature in spatial["features"] if feature["kind"] == "conical_hole"]
    assert sink["countersink_of"] == "feat.bracket_hole_0"
    [check] = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    [violation] = check["violations"]
    assert violation["features"] == ["feat.bracket_hole_0", "feat.bracket_bend_0"]
    assert violation["limit"] == pytest.approx(4.0)
    assert violation["observed"] == pytest.approx(22.261946710584652 - 16 - 3, abs=1e-6)
    assert violation["countersinks"] == [
        {"feature": "feat.bracket_hole_0", "countersink": sink["id"], "diameter": pytest.approx(6.0, abs=1e-6)}
    ]
