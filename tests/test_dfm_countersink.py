"""ADR 0079: ``hole_to_edge`` and ``min_web`` measure a countersunk hole at
its countersink's surface diameter, not at the bore wall.

Since ADR 0073 a countersunk hole is a ``cylindrical_hole`` bore plus a
``conical_hole`` whose ``countersink_of`` names the bore. Before ADR 0079 the
rules read only the bore's ``diameter``, so a 4 mm bore countersunk to 8 mm,
centred 5 mm from an edge, reported 3 mm of edge distance where 1 mm remains
at the surface.

All but the last test use synthetic ``spatial.json`` dictionaries and need no
kernel; the last runs a real countersunk plate through ``cadx run`` and
``cadx evaluate``.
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


# 40 x 40 x 2 plate; thickness axis z.
PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [40, 40, 2], "size": [40, 40, 2]}}


def _bore(feature_id: str, center: list[float], diameter: float = 4.0, **extra) -> dict:
    return {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "diameter": diameter,
        "axis": [0, 0, 1],
        "center": center,
        "through": True,
        "source_object": "obj.plate",
        **extra,
    }


def _sink(feature_id: str, bore_id: str | None, center: list[float], major: float | None = 8.0) -> dict:
    sink = {
        "id": feature_id,
        "kind": "conical_hole",
        "diameter_minor": 4.0,
        "included_angle_deg": 90.0,
        "depth": 2.0,
        "axis": [0, 0, 1],
        "center": center,
        "convex": False,
        "source_object": "obj.plate",
        "detected": True,
    }
    if major is not None:
        sink["diameter_major"] = major
    if bore_id is not None:
        sink["countersink_of"] = bore_id
    return sink


def _check(features: list[dict], rule: str, minimum: float, **extra) -> dict:
    spatial = {"objects": [PLATE], "features": features}
    return evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": rule, "min": minimum}], **extra})


# The brief's example: 4 mm bore, 8 mm countersink, centre 5 mm from the x=0 edge.
EDGE_BORE = _bore("feat.bore", [5, 20, 1])
EDGE_SINK = _sink("feat.sink", "feat.bore", [5, 20, 1.5])
EDGE_COUNTERSINK = {"feature": "feat.bore", "countersink": "feat.sink", "diameter": 8.0}


# ---------------------------------------------------------------- hole_to_edge


def test_hole_to_edge_measures_a_countersunk_hole_at_its_surface_diameter():
    result = _check([EDGE_BORE, EDGE_SINK], "hole_to_edge", 2.0)

    assert result["status"] == "fail"
    assert result["violations"] == [
        {
            "rule": "hole_to_edge",
            "features": ["feat.bore"],
            "observed": 1.0,
            "limit": 2.0,
            "countersinks": [EDGE_COUNTERSINK],
            "severity": "fail",
        }
    ]


def test_hole_to_edge_of_a_plain_hole_is_unchanged():
    """Failure criterion: a plain hole's distance and record do not change."""

    assert _check([EDGE_BORE], "hole_to_edge", 2.0)["violations"] == []
    assert _check([EDGE_BORE], "hole_to_edge", 4.0)["violations"] == [
        {"rule": "hole_to_edge", "features": ["feat.bore"], "observed": 3.0, "limit": 4.0, "severity": "fail"}
    ]


def test_hole_to_edge_in_the_flat_frame_uses_the_surface_diameter():
    """``diameter_major`` is a size, so it applies in the ADR 0044 flat frame too."""

    bore = _bore("feat.bore", [5, 0, 0])
    sink = _sink("feat.sink", "feat.bore", [99, 99, 99])  # folded-frame centre: never read
    result = _check([bore, sink], "hole_to_edge", 2.0, frame="flat", blank_length=40, blank_width=40)

    [violation] = result["violations"]
    assert violation["observed"] == 1.0
    assert violation["countersinks"] == [EDGE_COUNTERSINK]


def test_the_widest_of_two_countersinks_is_used():
    """A hole chamfered at both ends reaches its widest surface at the larger cone."""

    narrow = _sink("feat.sink_bottom", "feat.bore", [5, 20, 0.5], major=6.0)
    result = _check([EDGE_BORE, narrow, EDGE_SINK], "hole_to_edge", 2.0)

    [violation] = result["violations"]
    assert violation["observed"] == 1.0
    assert violation["countersinks"] == [EDGE_COUNTERSINK]


@pytest.mark.parametrize(
    "scope", [{"kind": "cylindrical_hole"}, {"exclude_detected": True}], ids=["kind-filter", "exclude-detected"]
)
def test_the_countersink_is_found_outside_the_checked_selection(scope):
    """The cone widens the hole even when the check does not select the cone."""

    result = _check([EDGE_BORE, EDGE_SINK], "hole_to_edge", 2.0, **scope)

    [violation] = result["violations"]
    assert violation["observed"] == 1.0
    assert violation["countersinks"] == [EDGE_COUNTERSINK]


@pytest.mark.parametrize(
    "sink",
    [_sink("feat.sink", "feat.bore", [5, 20, 1.5], major=4.0), _sink("feat.sink", "feat.bore", [5, 20, 1.5], major=None)],
    ids=["not-wider-than-bore", "no-major-diameter"],
)
def test_a_cone_that_does_not_widen_the_bore_leaves_it_unchanged(sink):
    result = _check([EDGE_BORE, sink], "hole_to_edge", 4.0)

    assert result["violations"] == [
        {"rule": "hole_to_edge", "features": ["feat.bore"], "observed": 3.0, "limit": 4.0, "severity": "fail"}
    ]


def test_a_countersunk_hole_is_reported_once_and_a_boreless_cone_not_at_all():
    """The cone is never judged itself; a cone with no bore is not a hole."""

    lone_cone = _sink("feat.dimple", None, [1, 1, 1.5])
    result = _check([EDGE_BORE, EDGE_SINK, lone_cone], "hole_to_edge", 100.0)

    assert [violation["features"] for violation in result["violations"]] == [["feat.bore"]]


# ---------------------------------------------------------------- min_web


def test_min_web_measures_both_countersunk_holes_at_their_surface():
    """Bores 10 mm apart: 6 mm of web between the bores, 2 mm between the countersinks."""

    features = [
        _bore("feat.a", [10, 20, 1]),
        _sink("feat.sink_a", "feat.a", [10, 20, 1.5]),
        _bore("feat.b", [20, 20, 1]),
        _sink("feat.sink_b", "feat.b", [20, 20, 1.5]),
    ]
    result = _check(features, "min_web", 3.0)

    assert result["violations"] == [
        {
            "rule": "min_web",
            "features": ["feat.a", "feat.b"],
            "observed": 2.0,
            "limit": 3.0,
            "countersinks": [
                {"feature": "feat.a", "countersink": "feat.sink_a", "diameter": 8.0},
                {"feature": "feat.b", "countersink": "feat.sink_b", "diameter": 8.0},
            ],
            "severity": "fail",
        }
    ]


def test_min_web_next_to_a_plain_hole_widens_only_the_countersunk_one():
    features = [_bore("feat.a", [10, 20, 1]), _sink("feat.sink_a", "feat.a", [10, 20, 1.5]), _bore("feat.b", [20, 20, 1])]
    result = _check(features, "min_web", 5.0)

    [violation] = result["violations"]
    assert violation["observed"] == 4.0
    assert violation["countersinks"] == [{"feature": "feat.a", "countersink": "feat.sink_a", "diameter": 8.0}]


def test_min_web_between_plain_holes_is_unchanged():
    result = _check([_bore("feat.a", [10, 20, 1]), _bore("feat.b", [20, 20, 1])], "min_web", 7.0)

    assert result["violations"] == [
        {"rule": "min_web", "features": ["feat.a", "feat.b"], "observed": 6.0, "limit": 7.0, "severity": "fail"}
    ]


# ---------------------------------------------------------------- rules this ADR leaves alone


def test_min_hole_diameter_still_judges_the_bore():
    result = _check([EDGE_BORE, EDGE_SINK], "min_hole_diameter", 5.0)

    assert result["violations"] == [
        {"rule": "min_hole_diameter", "features": ["feat.bore"], "observed": 4.0, "limit": 5.0, "severity": "fail"}
    ]


def test_hole_to_bend_uses_the_surface_radius():
    """ADR 0083 reversed ADR 0079 decision 7: the bend rule measures the
    countersink too (it used to report 8.0, from the bore)."""

    bore = _bore("feat.bore", [10, 20, 1])
    sink = _sink("feat.sink", "feat.bore", [10, 20, 1.5])
    bend = {"id": "feat.bend", "kind": "bend", "line": [[20, 0], [20, 40]], "source_object": "obj.plate"}
    result = _check([bore, sink, bend], "hole_to_bend", 9.0)

    [violation] = result["violations"]
    assert violation["observed"] == 6.0
    assert violation["countersinks"] == [{"feature": "feat.bore", "countersink": "feat.sink", "diameter": 8.0}]


# ---------------------------------------------------------------- kernel seam


_DESIGN = """\
from build123d import *
from cadx import publish


def build(params):
    # 40 x 40 x 10 plate centred on the origin; a 4 mm hole countersunk to
    # 8 mm at the top face, its axis 5 mm from the x = +20 edge.
    with BuildPart() as plate:
        Box(40, 40, 10)
        with Locations((15, 0, 5)):
            CounterSinkHole(radius=2, counter_sink_radius=4, counter_sink_angle=90)
    publish("plate", plate.part, role="final")
    return plate.part
"""

_REQUIREMENTS = {
    "checks": [
        {"id": "edge", "type": "manufacturability", "rules": [{"rule": "hole_to_edge", "min": 2.0}]},
    ]
}


@pytest.mark.kernel
def test_a_detected_countersink_sets_the_edge_distance_of_a_real_plate(tmp_path):
    """Detection (ADR 0073) and the rule together: the inspector links the cone
    to the bore, and ``hole_to_edge`` reports the 1 mm left at the surface."""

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
    [bore] = [feature for feature in spatial["features"] if feature["kind"] == "cylindrical_hole"]
    [sink] = [feature for feature in spatial["features"] if feature["kind"] == "conical_hole"]
    [check] = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    [violation] = check["violations"]
    assert violation["features"] == [bore["id"]]
    assert violation["observed"] == pytest.approx(1.0, abs=1e-6)
    assert violation["countersinks"] == [
        {"feature": bore["id"], "countersink": sink["id"], "diameter": pytest.approx(8.0, abs=1e-6)}
    ]
