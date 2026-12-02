"""ADR 0060: every check is validated against a per-type key table.

An unknown key, a missing required key, or a value of the wrong kind fails
that one check with an error that names the key; the other checks still
evaluate. An unknown ``type`` fails the same way (ADR 0078). Kernel-free and
in-process.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from cadx.evaluate import evaluate_run
from cadx.requirements import validate_check as _validate_check
from cadx.files import STARTER_REQUIREMENTS


def _box(label: str, low: list[float], high: list[float]) -> dict:
    return {
        "id": f"obj.{label}",
        "label": label,
        "bbox": {"min": low, "max": high, "size": [hi - lo for lo, hi in zip(low, high, strict=True)]},
        "mass_properties": {"center_of_mass": [(lo + hi) / 2 for lo, hi in zip(low, high, strict=True)]},
    }


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    spatial = {
        "objects": [_box("left", [0, 0, 0], [10, 10, 10]), _box("right", [15, 0, 0], [25, 10, 10])],
        "features": [{"id": "feat.h", "kind": "cylindrical_hole", "diameter": 6.0, "source_object": "obj.left"}],
        "assembly": {"center_of_mass": [12.5, 5, 5]},
    }
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    (run_dir / "bends.json").write_text(json.dumps({"bends": []}), encoding="utf-8")
    return run_dir


def _evaluate(tmp_path: Path, checks: list, run_dir: Path | None = None) -> dict:
    run_dir = run_dir or _run_dir(tmp_path)
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    evaluate_run(run_dir, requirements)
    records = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    return {record["id"]: record for record in records}


_GOOD = {"id": "good", "type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10}

# (check, substrings the error must contain)
_INVALID = [
    pytest.param(
        {"type": "dimension", "target": "obj.left.bbox.size.x", "equal": 10},
        ["'equal'", "did you mean 'equals'", "'equals', 'min', 'max'"],
        id="dimension-equal-typo",
    ),
    pytest.param(
        {"type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10, "tolerence": 0.1},
        ["'tolerence'", "did you mean 'tolerance'", "allowed keys for dimension"],
        id="dimension-tolerance-typo",
    ),
    pytest.param({"type": "dimension", "equals": 10}, ["missing required key 'target'"], id="dimension-no-target"),
    pytest.param(
        {"type": "dimension", "target": "obj.left.bbox.size.x", "equals": True},
        ["'equals'", "number"],
        id="number-rejects-bool",
    ),
    pytest.param(
        {"type": "topology", "target": "obj.left.topology.solids", "equals": "two"},
        ["'equals'", "number", "'two'"],
        id="topology-string-count",
    ),
    pytest.param(
        {"type": "clearance", "between": ["obj.left", "obj.right"], "min": 1, "method": "exakt"},
        ["'method'", "'exakt'", "'aabb'", "'exact'"],
        id="clearance-method-enum",
    ),
    pytest.param(
        {"type": "clearance", "between": ["obj.left"], "min": 1},
        ["'between'", "two"],
        id="clearance-between-pair",
    ),
    pytest.param(
        {"type": "feature_count", "selector": {"knd": "slot"}, "equals": 0},
        ["selector", "'knd'", "did you mean 'kind'"],
        id="selector-key-typo",
    ),
    pytest.param(
        {"type": "feature_alignment", "features": [{"id": "feat.h"}, {"idd": "feat.h"}]},
        ["features[1]", "'idd'"],
        id="alignment-selector-typo",
    ),
    pytest.param(
        {"type": "interference", "betwen": ["obj.left", "obj.right"]},
        ["'betwen'", "did you mean 'between'"],
        id="interference-typo",
    ),
    pytest.param(
        {"type": "center_of_mass", "target": "assembly"},
        ["'expected', 'region'"],
        id="center_of_mass-no-expectation",
    ),
    pytest.param(
        {"type": "center_of_mass", "region": {"min": [0, 0, 0], "maxx": [1, 1, 1]}},
        ["region", "'maxx'", "missing required key 'max'"],
        id="center_of_mass-region-keys",
    ),
    pytest.param(
        {"type": "stability", "support": [[0, 0], [1, 0], [0, 1]], "min_margn": 1},
        ["'min_margn'", "did you mean 'min_margin'"],
        id="stability-typo",
    ),
    pytest.param(
        {"type": "view_cone", "apex": [0, 0, 0], "axis": [1, 0, 0], "half_angle_deg": 30,
         "targets": ["obj.right"], "occluder": ["obj.left"]},
        ["'occluder'", "did you mean 'occluders'"],
        id="view_cone-occluder-typo",
    ),
    pytest.param(
        {"type": "view_cone", "apex": [0, 0, 0], "half_angle_deg": 30, "targets": ["obj.right"]},
        ["missing required key 'axis'"],
        id="view_cone-no-axis",
    ),
    pytest.param(
        {"type": "bend", "cont": 2}, ["'cont'", "did you mean 'count'"], id="bend-typo"
    ),
    pytest.param(
        {"type": "bend", "direction": "sideways"}, ["'direction'", "'up'", "'down'"], id="bend-direction-enum"
    ),
    pytest.param(
        {"type": "manufacturability", "rules": [{"rule": "min_hole_diameter", "min": 1, "severity": "warning"}]},
        ["rules[0]", "'severity'", "'warning'", "'warn'"],
        id="dfm-severity-enum",
    ),
    pytest.param(
        {"type": "manufacturability", "rules": [{"rule": "min_hole_diameter", "fator": 2}]},
        ["rules[0]", "'fator'", "did you mean 'factor'"],
        id="dfm-rule-key-typo",
    ),
    pytest.param(
        {"type": "manufacturability", "rules": [{"rule": "hole_to_edge", "blank_length": 50}]},
        ["rules[0]", "'blank_length'"],
        id="dfm-blank-length-only-on-min-flange",
    ),
    pytest.param(
        {"type": "manufacturability", "objct": "obj.left", "rules": []},
        ["'objct'", "did you mean 'object'"],
        id="dfm-check-key-typo",
    ),
    pytest.param(
        {"type": "manufacturability", "frame": "flatt", "rules": []},
        ["'frame'", "'flatt'"],
        id="dfm-frame-enum",
    ),
    pytest.param(
        {"type": "parametric", "params": [{"width": 1}], "checks": [], "fail_on_range_violaton": True},
        ["'fail_on_range_violaton'", "did you mean 'fail_on_range_violation'"],
        id="parametric-typo",
    ),
    pytest.param(
        {"type": "parametric", "params": [5], "checks": []},
        ["params[0]", "mapping"],
        id="parametric-set-not-mapping",
    ),
    pytest.param(
        {"type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10, "zzzz": 1},
        ["unknown key 'zzzz'", "allowed keys for dimension"],
        id="unknown-key-without-near-miss",
    ),
    pytest.param({"type": "dimension", "target": 5, "equals": 10}, ["'target'", "a string"], id="string-kind"),
    pytest.param({"type": "stability", "support": "corners"}, ["'support'", "a list"], id="list-kind"),
    pytest.param({"type": "center_of_mass", "region": 5}, ["'region'", "a mapping"], id="mapping-kind"),
    pytest.param(
        {"type": "manufacturability", "exclude_detected": "yes", "rules": []},
        ["'exclude_detected'", "true or false"],
        id="bool-kind",
    ),
    pytest.param(
        {"type": "manufacturability", "rules": ["min_hole_diameter"]},
        ["rules[0] must be a mapping"],
        id="dfm-rule-not-mapping",
    ),
    pytest.param(
        {"type": "feature_alignment", "features": ["feat.h", {"id": "feat.h"}]},
        ["features[0] must be a mapping"],
        id="selector-not-mapping",
    ),
    pytest.param(
        {"type": "parametric", "params": [{}], "checks": ["oops"]},
        ["checks[0]: check must be a mapping"],
        id="sub-check-not-mapping",
    ),
    pytest.param(
        {"type": "parametric", "params": [{}],
         "checks": [{"type": "dimension", "target": "obj.left.bbox.size.x", "equals": 1}]},
        ["checks[0]: check is missing required key(s) ['id']"],
        id="sub-check-without-id",
    ),
]


@pytest.mark.parametrize(("bad", "fragments"), _INVALID)
def test_invalid_check_fails_alone_with_named_key(tmp_path, bad, fragments):
    records = _evaluate(tmp_path, [{"id": "bad", **bad}, _GOOD])

    assert records["bad"]["status"] == "fail"
    for fragment in fragments:
        assert fragment in records["bad"]["error"], records["bad"]["error"]
    assert records["good"]["status"] == "pass"


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(
            {"type": "dimension", "target": "obj.left.bbox.size.x", "equals": 10,
             "description": "plate width", "note": "from the drawing"},
            id="annotations-on-check",
        ),
        pytest.param(
            {"type": "feature_count", "selector": {"kind": "cylindrical_hole", "note": "mounting"}, "equals": 1},
            id="annotation-in-selector",
        ),
        pytest.param(
            {"type": "manufacturability", "thickness": None, "frame": "flat",
             "rules": [{"rule": "min_flange", "blank_length": 50, "description": "short leg"}]},
            id="min-flange-blank-length-and-null-thickness",
        ),
        pytest.param(
            {"type": "stability", "target": "assembly", "support": [[0, 0], [30, 0], [30, 10], [0, 10]],
             "com_height": None},
            id="nullable-com-height",
        ),
        pytest.param(
            {"type": "view_cone", "apex": [-50, 5, 5], "axis": [1, 0, 0], "half_angle_deg": 45,
             "targets": ["obj.right"], "occluders": None},
            id="nullable-occluders",
        ),
        pytest.param(
            {"type": "manufacturability", "rules": [{"rule": "no_such_rule", "anything": 1}]},
            id="unknown-rule-name-left-to-dfm",
        ),
    ],
)
def test_valid_checks_are_not_rejected(tmp_path, check):
    record = _evaluate(tmp_path, [{"id": "ok", **check}])["ok"]

    # The unknown-rule case fails, but through dfm's own rule-name error.
    if check["type"] == "manufacturability" and check["rules"][0]["rule"] == "no_such_rule":
        assert "no_such_rule" in record["error"] and "anything" not in record["error"]
    else:
        assert record["status"] == "pass", record


def test_invalid_parametric_sub_check_fails_before_any_set_runs(tmp_path):
    """No snapshot exists, so running a set would fail differently; the old sweep stays."""

    run_dir = _run_dir(tmp_path)
    old = run_dir / "sweeps" / "stack" / "0001"
    old.mkdir(parents=True)
    (old / "keep.txt").write_text("earlier sweep", encoding="utf-8")
    check = {
        "id": "stack",
        "type": "parametric",
        "params": [{"width": 1}],
        "checks": [{"id": "w", "type": "dimension", "target": "obj.plate.bbox.size.x", "equal": 1}],
    }
    record = _evaluate(tmp_path, [check, _GOOD], run_dir)["stack"]

    assert record["status"] == "fail"
    assert "checks[0] ('w')" in record["error"] and "'equal'" in record["error"]
    assert "sets" not in record
    assert (old / "keep.txt").read_text(encoding="utf-8") == "earlier sweep"


@pytest.mark.parametrize("sub_type", ["bogus", "symmetry"])
def test_parametric_sub_check_of_unknown_type_fails_the_parametric_check(tmp_path, sub_type):
    check = {"id": "stack", "type": "parametric", "params": [{}], "checks": [{"id": "s", "type": sub_type}]}
    record = _evaluate(tmp_path, [check, _GOOD])

    assert record["stack"]["status"] == "fail"
    assert "checks[0] ('s'): " in record["stack"]["error"] and repr(sub_type) in record["stack"]["error"]
    assert "sets" not in record["stack"]
    assert record["good"]["status"] == "pass"


@pytest.mark.parametrize("check_type", ["symmetry", "visual", "bogus"])
def test_unknown_type_fails_alone(tmp_path, check_type):
    """ADR 0078: an unknown type is an invalid check, not an abort."""

    record = _evaluate(tmp_path, [{"id": "x", "type": check_type, "anything": 1}, _GOOD])

    assert record["x"]["status"] == "fail"
    assert repr(check_type) in record["x"]["error"]
    assert record["good"]["status"] == "pass"


def _readme_checks() -> list[dict]:
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    checks: list[dict] = []
    for block in re.findall(r"```yaml\n(.*?)```", readme, re.S):
        loaded = yaml.safe_load(block)
        entries = loaded.get("checks", []) if isinstance(loaded, dict) else loaded
        for entry in entries or []:
            checks.append(entry)
            checks.extend(entry.get("checks", []) if entry.get("type") == "parametric" else [])
    return checks


def test_readme_and_starter_examples_validate():
    """Every documented example and the `cadx init` starter pass validation."""

    checks = yaml.safe_load(STARTER_REQUIREMENTS)["checks"] + _readme_checks()
    assert len(checks) >= 5
    assert {check["id"]: _validate_check(check) for check in checks} == {check["id"]: None for check in checks}


@pytest.mark.parametrize(
    ("check", "fragment"),
    [
        # A bend check with no clause, or with only a tolerance or a part
        # scope, asserts nothing about any bend.
        ({"id": "v", "type": "bend"}, "'count'"),
        ({"id": "v", "type": "bend", "tolerance": 0.5}, "'count'"),
        ({"id": "v", "type": "bend", "object": "obj.left"}, "'count'"),
        # A manufacturability check with no rules runs no rule.
        ({"id": "v", "type": "manufacturability"}, "'rules'"),
        ({"id": "v", "type": "manufacturability", "thickness": 2.0}, "'rules'"),
        ({"id": "v", "type": "manufacturability", "rules": []}, "'rules'"),
    ],
)
def test_check_that_asserts_nothing_fails_instead_of_passing(tmp_path, check, fragment):
    results = _evaluate(tmp_path, [check, _GOOD])

    assert results["v"]["status"] == "fail"
    assert fragment in results["v"]["error"]
    assert results["good"]["status"] == "pass"


@pytest.mark.parametrize(
    "check",
    [
        {"id": "v", "type": "parametric", "params": []},
        {"id": "v", "type": "view_cone", "apex": [-50, 5, 5], "axis": [1, 0, 0], "half_angle_deg": 45, "targets": []},
    ],
)
def test_empty_list_of_cases_fails_instead_of_passing(tmp_path, check):
    record = _evaluate(tmp_path, [check])["v"]

    assert record["status"] == "fail"
    assert "empty list" in record["error"]
