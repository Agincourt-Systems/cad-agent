"""ADR 0086, addendum 1: a through hole without a ``length`` spans a known thickness.

A hole that only a publication describes has no axial span unless its author
wrote one, so ``min_web`` measured it between centers and reported a web that
was too large beside a hole centered at another height. A through hole now
takes the check's ``thickness``, or the owning object's sheet thickness, as
its span. The bounding-box thickness is never used for this.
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

SHEET = {"blank_length": 80.0, "blank_width": 40.0, "thickness": 3.0}


def _obj(size=(60, 40, 10), sheet=None):
    obj = {"id": "obj.part", "label": "part", "bbox": {"min": [0, 0, 0], "max": list(size), "size": list(size)}}
    if sheet is not None:
        obj["metadata"] = {"sheet": sheet}
    return obj


def _published(feature_id, center, diameter=4.0, axis=(0, 0, 1), through=True, **extra):
    """A hole as ``publish_feature`` or ``publish_sheet_metal`` records it."""

    hole = {"id": feature_id, "kind": "cylindrical_hole", "diameter": diameter, "center": list(center),
            "source_object": "obj.part", **extra}
    if axis is not None:
        hole["axis"] = list(axis)
    if through is not None:
        hole["through"] = through
    return hole


def _wide(center, depth):
    """The detected wide bore of a counterbore, 8 mm across."""

    return {"id": "feat.wide", "kind": "cylindrical_hole", "diameter": 8.0, "center": list(center), "axis": [0, 0, 1],
            "through": False, "depth": depth, "detected": True, "source_object": "obj.part"}


def _observed(features, minimum, obj, **check):
    spatial = {"objects": [obj], "features": features}
    rules = [{"rule": "min_web", "min": minimum}]
    result = evaluate_manufacturability(spatial, {"id": "dfm", "rules": rules, **check})
    return {tuple(violation["features"]): violation["observed"] for violation in result["violations"]}


# 10 mm plate: the wide bore runs z 7..10; the published hole is 10 mm away.
WIDE_10 = _wide([20, 20, 8.5], 3.0)
CENTERS = 10.0 - 4.0 - 2.0  # between the axis lines
BETWEEN_CENTERS = sqrt(10**2 + 3.5**2) - 4.0 - 2.0


@pytest.mark.parametrize("z", [0.0, 5.0, 10.0], ids=["bottom-face", "mid-depth", "top-face"])
def test_a_published_through_hole_spans_the_checks_thickness(z):
    features = [WIDE_10, _published("feat.mount", [30, 20, z])]

    assert _observed(features, 4.5, _obj(), thickness=10.0) == {("feat.wide", "feat.mount"): pytest.approx(CENTERS)}


def test_a_published_through_hole_spans_the_sheet_thickness():
    # 3 mm sheet: the wide bore runs z 1.5..3; the authored hole is at z 0.
    features = [_wide([20, 20, 2.25], 1.5), _published("feat.part_hole_0", [30, 20, 0.0])]

    observed = _observed(features, 4.1, _obj((80, 40, 3), sheet=SHEET))

    assert observed == {("feat.wide", "feat.part_hole_0"): pytest.approx(CENTERS)}


def test_the_checks_thickness_wins_over_the_sheet_thickness():
    """Stated 1 mm thick, a hole centered 3.5 mm below the wide bore's middle
    shares no height with it (reach 1 + 1.5); at the sheet's 3 mm it would."""

    features = [WIDE_10, _published("feat.mount", [30, 20, 5.0])]

    assert _observed(features, 4.5, _obj(sheet=SHEET), thickness=1.0) == {}
    assert _observed(features, 4.5, _obj(sheet=SHEET)) == {("feat.wide", "feat.mount"): pytest.approx(CENTERS)}


def test_two_published_holes_centered_on_opposite_faces_share_the_wall():
    features = [_published("feat.a", [20, 20, 0.0]), _published("feat.b", [29, 20, 10.0])]

    assert _observed(features, 6.0, _obj(), thickness=10.0) == {("feat.a", "feat.b"): pytest.approx(5.0)}


def test_a_detected_through_hole_from_an_older_cadx_spans_half_each_way():
    old = _published("feat.auto_part_cylindrical_hole_2", [30, 20, 5.0], detected=True)

    assert _observed([WIDE_10, old], 4.5, _obj(), thickness=10.0) == {
        ("feat.wide", "feat.auto_part_cylindrical_hole_2"): pytest.approx(CENTERS)
    }


def test_published_holes_in_two_walls_are_not_paired():
    """3 mm walls 30 mm apart; the holes are 3 mm apart in the wall plane."""

    features = [
        _published("feat.left", [1.5, 10, 10], 5.0, (1, 0, 0)),
        _published("feat.right", [31.5, 13, 10], 5.0, (1, 0, 0)),
    ]

    assert _observed(features, 3.0, _obj((33, 40, 20)), thickness=3.0) == {}


def test_a_recorded_length_wins_over_the_thickness():
    features = [
        _published("feat.left", [1.5, 10, 10], 5.0, (1, 0, 0), length=3.0),
        _published("feat.right", [31.5, 13, 10], 5.0, (1, 0, 0), length=3.0),
    ]

    assert _observed(features, 3.0, _obj((33, 40, 20)), thickness=40.0) == {}


# ----------------------------------------------- measured as before


def test_the_bounding_box_thickness_is_not_a_span():
    """No stated thickness: the limit comes from the 10 mm bounding box
    (factor 0.5), and the pair is still measured between centers."""

    spatial = {"objects": [_obj()], "features": [WIDE_10, _published("feat.mount", [30, 20, 5.0])]}

    result = evaluate_manufacturability(spatial, {"id": "dfm", "rules": [{"rule": "min_web", "factor": 0.5}]})

    [violation] = result["violations"]
    assert violation["limit"] == 5.0
    assert violation["observed"] == pytest.approx(BETWEEN_CENTERS)


@pytest.mark.parametrize(
    "mount",
    [
        _published("feat.mount", [30, 20, 5.0], through=False),
        _published("feat.mount", [30, 20, 5.0], through=None),
        _published("feat.mount", [30, 20, 5.0], axis=None),
        _published("feat.mount", [30, 20, 5.0], axis=(1, 0, 0)),
    ],
    ids=["not-through", "through-unstated", "no-axis", "perpendicular"],
)
def test_a_hole_the_rule_does_not_cover_keeps_the_center_distance(mount):
    assert _observed([WIDE_10, mount], 5.0, _obj(), thickness=10.0) == {
        ("feat.wide", "feat.mount"): pytest.approx(BETWEEN_CENTERS)
    }


@pytest.mark.parametrize("thickness", ["3", 0, -3.0, True, None, float("nan"), float("inf")],
                         ids=["string", "zero", "negative", "bool", "null", "nan", "inf"])
def test_an_unusable_sheet_thickness_is_not_a_span(thickness):
    features = [_wide([20, 20, 2.25], 1.5), _published("feat.part_hole_0", [30, 20, 0.0])]
    obj = _obj((80, 40, 3), sheet={**SHEET, "thickness": thickness})

    assert _observed(features, 5.0, obj) == {
        ("feat.wide", "feat.part_hole_0"): pytest.approx(sqrt(10**2 + 2.25**2) - 4.0 - 2.0)
    }


# ------------------------------------------------------------ kernel seam


_DESIGN = """\
from dataclasses import replace

from build123d import *
from cadx import publish_sheet_metal
from cadx.sheetmetal import bend


def build(params):
    # 3 mm sheet, one 90 degree bend, width centered so the flat and folded
    # frames agree on the base flange. Two authored 4 mm holes 10 mm apart;
    # the first is counterbored to 8 mm, 1.5 mm deep, on the folded solid.
    part = bend(
        40, 30, angle_deg=90, inside_radius=3, k_factor=0.44, thickness=3, width=30, direction="up",
        holes=[{"flange": 0, "u": 10, "v": 0, "diameter": 4}, {"flange": 0, "u": 20, "v": 0, "diameter": 4}],
        center_width=True,
    )
    solid = part.folded - Pos(10, 0, 2.25) * Cylinder(4, 1.5)
    publish_sheet_metal("bracket", replace(part, folded=solid), role="final")
    return solid
"""


@pytest.mark.kernel
def test_a_counterbore_beside_an_authored_hole_on_a_real_bracket_reports_the_true_web(tmp_path):
    """Where the frames agree, detection confirms the authored holes and they
    gain ``length``; the wide bore to the second hole is 10 - 4 - 2."""

    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}

    def cadx(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "cadx.cli", *args], cwd=tmp_path, env=env, text=True, capture_output=True, check=False
        )

    (tmp_path / "design.py").write_text(textwrap.dedent(_DESIGN), encoding="utf-8")
    ran = cadx("run", "design.py")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    run_dir = tmp_path / json.loads(ran.stdout)["artifact_dir"]
    requirements = {"checks": [{"id": "web", "type": "manufacturability", "rules": [{"rule": "min_web", "min": 4.1}]}]}
    (tmp_path / "requirements.yaml").write_text(json.dumps(requirements), encoding="utf-8")

    evaluated = cadx("evaluate", str(run_dir), "--requirements", "requirements.yaml")

    assert evaluated.returncode == 1, evaluated.stdout + evaluated.stderr
    [check] = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    [violation] = check["violations"]
    assert violation["features"] == ["feat.bracket_hole_1", "feat.auto_bracket_cylindrical_hole_1"]
    assert violation["observed"] == pytest.approx(4.0, abs=1e-6)
