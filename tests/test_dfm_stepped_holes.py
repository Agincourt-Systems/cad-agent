"""``min_web`` does not pair two steps of one hole.

ADR 0066 records a counterbored hole as two coaxial ``cylindrical_hole``
features: the narrow through bore and the wide blind bore. ``min_web`` paired
every two holes on one object, so it measured the gap between a hole and its
own counterbore (negative: one lies inside the other) and failed every
counterbored hole. Two holes are steps of one hole when they are on the same
object, have different diameters, and lie on one axis line (parallel axes,
lines within 0.05 mm); such a pair is not a web.

All but the last test use synthetic ``spatial.json`` dictionaries and need no
kernel; the last runs a real counterbored plate through ``cadx run`` and
``cadx evaluate``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from math import sqrt
from pathlib import Path

import pytest

from cadx.dfm import evaluate_manufacturability


# 40 x 40 x 10 plate; thickness axis z.
PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [40, 40, 10], "size": [40, 40, 10]}}


def _hole(feature_id: str, center: list[float], diameter: float, axis: list[float] | None = None, **extra) -> dict:
    hole = {
        "id": feature_id,
        "kind": "cylindrical_hole",
        "diameter": diameter,
        "center": center,
        "source_object": "obj.plate",
        **extra,
    }
    if axis is not None:
        hole["axis"] = axis
    return hole


def _web(features: list[dict], minimum: float) -> dict:
    spatial = {"objects": [PLATE], "features": features}
    return evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "min": minimum}]})


# A counterbore as detection records it: 4 mm through bore (centre at the
# middle of the 10 mm plate) and 8 mm blind bore 3 mm deep from the top face.
NARROW = _hole("feat.narrow", [20, 20, 5], 4.0, [0, 0, 1], through=True)
WIDE = _hole("feat.wide", [20, 20, 8.5], 8.0, [0, 0, 1], through=False, depth=3.0)
# Web from WIDE to a 4 mm hole at [30, 20, 5]. The rule measures the 3D
# distance between centres, and WIDE's centre is 3.5 mm up the axis.
WIDE_TO_THIRD = sqrt(10**2 + 3.5**2) - 4.0 - 2.0


def test_a_counterbored_hole_alone_has_no_web():
    result = _web([NARROW, WIDE], 2.0)

    assert result["status"] == "pass"
    assert result["violations"] == []


@pytest.mark.parametrize(
    "wide_axis", [[0, 0, -1], [0, 0, 1]], ids=["opposite-sense", "same-sense"]
)
def test_a_cylinder_axis_sense_does_not_matter(wide_axis):
    wide = {**WIDE, "axis": wide_axis}

    assert _web([NARROW, wide], 2.0)["violations"] == []


def test_a_tilted_counterbore_is_recognised_by_its_axis_line():
    """The centres differ along the axis; only the axis line is compared."""

    unit = [1 / sqrt(2), 1 / sqrt(2), 0.0]
    narrow = _hole("feat.narrow", [20, 20, 5], 4.0, unit)
    wide = _hole("feat.wide", [20 + 3 * unit[0], 20 + 3 * unit[1], 5], 8.0, [2, 2, 0])

    assert _web([narrow, wide], 2.0)["violations"] == []


def test_a_three_step_hole_has_no_web():
    smallest = _hole("feat.small", [20, 20, 1], 3.0, [0, 0, 1])

    assert _web([smallest, NARROW, WIDE], 2.0)["violations"] == []


@pytest.mark.parametrize(
    ("offset", "is_step"), [(0.04, True), (0.06, False)], ids=["within-0.05", "beyond-0.05"]
)
def test_the_axis_lines_must_coincide_within_0_05_mm(offset, is_step):
    wide = {**WIDE, "center": [20 + offset, 20, 8.5]}

    violations = _web([NARROW, wide], 2.0)["violations"]

    if is_step:
        assert violations == []
    else:
        [violation] = violations
        assert violation["features"] == ["feat.narrow", "feat.wide"]
        assert violation["observed"] == pytest.approx(sqrt(offset**2 + 3.5**2) - 6.0)


def test_partly_overlapping_holes_on_different_axes_are_a_zero_web():
    """Two holes drilled 1 mm apart merge: the material between them is gone."""

    features = [_hole("feat.a", [20, 20, 5], 4.0, [0, 0, 1]), _hole("feat.b", [21, 20, 5], 4.0, [0, 0, 1])]

    assert _web(features, 2.0)["violations"] == [
        {"rule": "min_web", "features": ["feat.a", "feat.b"], "observed": -3.0, "limit": 2.0, "severity": "fail"}
    ]


def test_holes_of_different_size_on_parallel_displaced_axes_still_pair():
    features = [_hole("feat.a", [20, 20, 5], 4.0, [0, 0, 1]), _hole("feat.b", [23.5, 20, 5], 8.0, [0, 0, 1])]

    [violation] = _web(features, 2.0)["violations"]

    assert violation["observed"] == pytest.approx(-2.5)


def test_coaxial_holes_of_equal_diameter_are_not_steps():
    """Equal bores on one axis (a hole through two walls) are not a stepped
    hole; this change leaves their record as it was."""

    features = [_hole("feat.a", [20, 20, 1], 4.0, [0, 0, 1]), _hole("feat.b", [20, 20, 9], 4.0, [0, 0, 1])]

    assert _web(features, 5.0)["violations"] == [
        {"rule": "min_web", "features": ["feat.a", "feat.b"], "observed": 4.0, "limit": 5.0, "severity": "fail"}
    ]


@pytest.mark.parametrize(
    "wide_axis", [None, [1, 0, 0], [0, 0, 0]], ids=["no-axis", "perpendicular", "zero-length"]
)
def test_holes_without_a_common_axis_line_still_pair(wide_axis):
    wide = _hole("feat.wide", [20, 20, 8.5], 8.0, wide_axis)

    [violation] = _web([NARROW, wide], 2.0)["violations"]

    assert violation["observed"] == pytest.approx(3.5 - 6.0)


def test_a_malformed_axis_on_a_candidate_step_fails_the_check_naming_it():
    """The rule now reads ``axis``; ADR 0072 makes a bad vector a named error."""

    wide = {**WIDE, "axis": [0, 1]}
    spatial = {"objects": [PLATE], "features": [NARROW, wide]}
    check = {"id": "dfm", "rules": [{"rule": "min_web", "min": 2.0}]}

    with pytest.raises(ValueError, match="feat.wide"):
        evaluate_manufacturability(spatial, check)


def test_a_third_hole_is_measured_from_the_wide_bore():
    """The counterbore is its own feature, so a neighbour sees its 8 mm edge."""

    third = _hole("feat.third", [30, 20, 5], 4.0, [0, 0, 1], through=True)

    assert _web([NARROW, WIDE, third], 5.0)["violations"] == [
        {"rule": "min_web", "features": ["feat.wide", "feat.third"], "observed": WIDE_TO_THIRD, "limit": 5.0, "severity": "fail"}
    ]
    # Below the wide bore's gap only the narrow bore's 6 mm gap is too small.
    assert [violation["features"] for violation in _web([NARROW, WIDE, third], 7.0)["violations"]] == [
        ["feat.narrow", "feat.third"],
        ["feat.wide", "feat.third"],
    ]


def test_a_counterbored_hole_with_a_countersink_keeps_both_rules():
    """ADR 0079 still widens a step to its countersink; the steps still do not pair.

    The narrow bore is countersunk to 9 mm at the bottom face, wider than the
    8 mm counterbore, so the neighbour's smallest web is at that countersink.
    """

    sink = {
        "id": "feat.sink",
        "kind": "conical_hole",
        "diameter_major": 9.0,
        "diameter_minor": 4.0,
        "axis": [0, 0, -1],
        "center": [20, 20, 1],
        "countersink_of": "feat.narrow",
        "source_object": "obj.plate",
    }
    third = _hole("feat.third", [30, 20, 5], 4.0, [0, 0, 1])

    violations = _web([NARROW, WIDE, sink, third], 5.0)["violations"]

    assert violations == [
        {
            "rule": "min_web",
            "features": ["feat.narrow", "feat.third"],
            "observed": 3.5,
            "limit": 5.0,
            "countersinks": [{"feature": "feat.narrow", "countersink": "feat.sink", "diameter": 9.0}],
            "severity": "fail",
        },
        {"rule": "min_web", "features": ["feat.wide", "feat.third"], "observed": WIDE_TO_THIRD, "limit": 5.0, "severity": "fail"},
    ]


# ---------------------------------------------------------------- kernel seam


_DESIGN = """\
from build123d import *
from cadx import publish


def build(params):
    # 60 x 40 x 10 plate centred on the origin. A 4 mm hole counterbored to
    # 8 mm, 3 mm deep, at x = -15; two plain 4 mm holes 5 mm apart (1 mm of
    # web) at x = +15.
    with BuildPart() as plate:
        Box(60, 40, 10)
        with Locations((-15, 0, 5)):
            CounterBoreHole(radius=2, counter_bore_radius=4, counter_bore_depth=3)
        with Locations((15, -2.5, 5), (15, 2.5, 5)):
            Hole(radius=2)
    publish("plate", plate.part, role="final")
    return plate.part
"""

_REQUIREMENTS = {
    "checks": [
        {"id": "web", "type": "manufacturability", "rules": [{"rule": "min_web", "min": 2.0}]},
    ]
}


@pytest.mark.kernel
def test_a_detected_counterbore_is_not_a_web_on_a_real_plate(tmp_path):
    """Detection (ADR 0066) and the rule together: only the two plain holes
    are too close; the counterbore's two bores are not paired."""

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
    holes = [feature for feature in spatial["features"] if feature["kind"] == "cylindrical_hole"]
    plain = sorted(feature["id"] for feature in holes if feature["center"][0] > 0)
    assert len(holes) == 4 and len(plain) == 2
    [check] = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    [violation] = check["violations"]
    assert sorted(violation["features"]) == plain
    assert violation["observed"] == pytest.approx(1.0, abs=1e-6)
