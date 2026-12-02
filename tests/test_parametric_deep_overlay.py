"""ADR 0070: a parametric set overlays nested parameter mappings key by key.

A set that names one key of a mapping-valued parameter keeps the run's other
keys of that mapping; lists, scalars, and type mismatches are replaced whole.
Kernel-free: the design publishes dict geometry whose bbox encodes the
parameters it received, so each check observes what ran.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from cadx.evaluate import evaluate_run, sweep_run
from cadx.parametric import overlay_params as _overlay_params
from cadx.runner import run_design


# x = motor.kv / 100, y = motor.poles (default 2), z = number of tags.
DESIGN = """
from cadx import publish


def build(params):
    motor = params["motor"]
    kv = motor["kv"] if isinstance(motor, dict) else motor
    poles = motor.get("poles", 2) if isinstance(motor, dict) else 2
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [kv / 100, poles, len(params["tags"])]}}, role="final")
"""

RUN_PARAMS = {"motor": {"kv": 900, "poles": 14}, "tags": ["a", "b", "c"]}


def _run(tmp_path: Path) -> Path:
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    params = tmp_path / "params.yaml"
    params.write_text(yaml.safe_dump(RUN_PARAMS), encoding="utf-8")
    payload = run_design(tmp_path / "design.py", params, tmp_path / "runs", 30)
    assert payload["status"] == "ok", payload
    return Path(payload["artifact_dir"])


def _requirements(tmp_path: Path, sets: list[dict]) -> Path:
    sizes = [
        {"id": axis, "type": "dimension", "target": f"obj.plate.bbox.size.{axis}", "min": 0}
        for axis in ("x", "y", "z")
    ]
    check = {"id": "motors", "type": "parametric", "params": sets, "checks": sizes}
    path = tmp_path / "requirements.yaml"
    path.write_text(json.dumps({"checks": [check]}), encoding="utf-8")
    return path


def _observed(sweep: dict) -> list[tuple[float, float, float]]:
    return [tuple(check["observed"] for check in entry["checks"]) for entry in sweep["sets"]]


def test_a_set_that_names_one_nested_key_keeps_the_others(tmp_path):
    run_dir = _run(tmp_path)
    sets = [{"motor": {"kv": 1200}}, {"tags": ["x"]}]

    evaluate_run(run_dir, _requirements(tmp_path, sets))

    sweep = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"][0]
    # Set 1 keeps poles 14 and the three tags; set 2 keeps kv 900, not set 1's
    # 1200 (the overlay does not leak between sets), and replaces the list whole.
    assert _observed(sweep) == [(12.0, 14.0, 3.0), (9.0, 14.0, 1.0)]
    assert sweep["base_params"] == RUN_PARAMS
    assert [entry["params"] for entry in sweep["sets"]] == sets  # as written (ADR 0058)
    resolved = sorted((run_dir / "sweeps" / "motors").glob("*/params.resolved.yaml"))
    assert yaml.safe_load(resolved[0].read_text(encoding="utf-8")) == {
        "motor": {"kv": 1200, "poles": 14},
        "tags": ["a", "b", "c"],
    }


def test_sweep_command_overlays_the_same_way(tmp_path):
    run_dir = _run(tmp_path)

    payload = sweep_run(run_dir, _requirements(tmp_path, [{"motor": {"kv": 1200}}]))

    assert _observed(payload["sweeps"][0]) == [(12.0, 14.0, 3.0)]


def test_a_scalar_set_value_replaces_a_mapping(tmp_path):
    run_dir = _run(tmp_path)

    evaluate_run(run_dir, _requirements(tmp_path, [{"motor": 500}]))

    sweep = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"][0]
    assert _observed(sweep) == [(5.0, 2.0, 3.0)]  # poles falls to the design default: the mapping is gone


@pytest.mark.parametrize(
    ("base", "overlay", "expected"),
    [
        pytest.param({"a": 1, "b": 2}, {"b": 3}, {"a": 1, "b": 3}, id="flat-scalars-unchanged"),
        pytest.param({"a": 1}, {"c": 3}, {"a": 1, "c": 3}, id="new-top-level-key"),
        pytest.param(
            {"m": {"kv": 900, "poles": 14}}, {"m": {"kv": 1200}}, {"m": {"kv": 1200, "poles": 14}}, id="one-level"
        ),
        pytest.param(
            {"f": {"arm": {"length": 50, "width": 8}, "mass": 3}},
            {"f": {"arm": {"length": 60}}},
            {"f": {"arm": {"length": 60, "width": 8}, "mass": 3}},
            id="two-levels",
        ),
        pytest.param({"m": {"kv": 900}}, {"m": {"poles": 14}}, {"m": {"kv": 900, "poles": 14}}, id="new-nested-key"),
        pytest.param({"t": [1, 2, 3]}, {"t": [9]}, {"t": [9]}, id="list-replaced-whole"),
        pytest.param({"m": {"kv": 900}}, {"m": 5}, {"m": 5}, id="mapping-replaced-by-scalar"),
        pytest.param({"m": 5}, {"m": {"kv": 900}}, {"m": {"kv": 900}}, id="scalar-replaced-by-mapping"),
        pytest.param({"m": {"kv": 900}}, {"m": None}, {"m": None}, id="null-replaces"),
        pytest.param({"m": {"kv": 900}}, {"m": {}}, {"m": {"kv": 900}}, id="empty-mapping-changes-nothing"),
        pytest.param({"m": [{"a": 1}]}, {"m": [{"b": 2}]}, {"m": [{"b": 2}]}, id="list-of-mappings-replaced"),
    ],
)
def test_overlay_rule(base, overlay, expected):
    before = copy.deepcopy(base)
    set_before = copy.deepcopy(overlay)

    result = _overlay_params(base, overlay)

    assert result == expected
    assert base == before and overlay == set_before  # neither input is mutated


def test_overlay_result_shares_no_mapping_with_the_inputs():
    """A later edit of one set's parameters must not reach the run's record."""

    base = {"m": {"kv": 900, "inner": {"a": 1}}}
    overlay = {"m": {"kv": 1200}, "n": {"b": 2}}

    result = _overlay_params(base, overlay)
    result["m"]["inner"]["a"] = 99
    result["n"]["b"] = 99

    assert base["m"]["inner"]["a"] == 1 and overlay["n"]["b"] == 2
