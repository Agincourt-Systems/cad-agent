"""No cadx artifact or stdout payload holds NaN or Infinity (ADR 0084).

JSON has no non-finite numbers and strict parsers reject a document that
holds one. Requirements and params files (YAML ``.inf``/``.nan``) are rejected
at validation, a write or print that would emit one names the value's JSON
path, and an artifact that holds one is a named read error. Every test parses
stdout and every written file with a parser that rejects the constants.
Kernel-free.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from cadx import cli
from cadx.cli import main
from cadx.dfm import RULES
from cadx.files import ArtifactFileError, ParamsFileError, find_non_finite, load_params, read_json, write_json
from cadx.requirements import _CHECK_SCHEMAS, _RULE_BASE, _RULE_EXTRA, _Schema, validate_check


INF = float("inf")
NAN = float("nan")
NON_FINITE = [INF, -INF, NAN]
NON_FINITE_IDS = ["inf", "-inf", "nan"]


def _reject_constant(name: str) -> None:
    raise AssertionError(f"non-finite JSON constant {name}")


def _strict_loads(text: str) -> Any:
    return json.loads(text, parse_constant=_reject_constant)


def _assert_strict_tree(root: Path) -> None:
    for path in root.rglob("*.json"):
        _strict_loads(path.read_text(encoding="utf-8"))


# --- requirements: every number-kind key, from the kind table ---------------

# One valid entry per check type; the test below fails when a type is added
# to the table without one, so the parametrization covers it.
BASE_CHECKS: dict[str, dict[str, Any]] = {
    "dimension": {"target": "obj.a.bbox.size.x", "equals": 10},
    "topology": {"target": "obj.a.bbox.size.x", "equals": 10},
    "clearance": {"between": ["obj.a", "obj.b"], "min": 1},
    "feature_count": {"kind": "cylindrical_hole", "equals": 0},
    "feature_dimension": {"property": "diameter", "kind": "cylindrical_hole", "equals": 5},
    "feature_alignment": {"features": [{"id": "feat.x"}, {"id": "feat.y"}]},
    "interference": {"between": ["obj.a", "obj.b"]},
    "center_of_mass": {"expected": [0, 0, 0], "region": {"min": [-1, -1, -1], "max": [1, 1, 1]}},
    "stability": {"support": [[0, 0], [10, 0], [0, 10]]},
    "view_cone": {"apex": [0, 0, 100], "axis": [0, 0, -1], "half_angle_deg": 30, "targets": ["obj.a"]},
    "bend": {"count": 0},
    "manufacturability": {"rules": [{"rule": "min_hole_diameter", "min": 1}]},
    "parametric": {"params": [{"w": 1}], "checks": [{"id": "s", "type": "dimension", "target": "obj.a.bbox.size.x", "min": 1}]},
}


def _number_paths(schema: _Schema, prefix: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """Every key path whose kind admits a number, through nested key tables."""

    paths: list[tuple[Any, ...]] = []
    for key, kind in {**schema.required, **schema.optional}.items():
        if kind in ("number", "number?"):
            paths.append((*prefix, key))
        elif isinstance(kind, _Schema):
            paths.extend(_number_paths(kind, (*prefix, key)))
        if isinstance(schema.items.get(key), _Schema):
            paths.extend(_number_paths(schema.items[key], (*prefix, key, 0)))
    return paths


def _cases() -> list[tuple[dict[str, Any], tuple[Any, ...]]]:
    """(check, path of the value to replace) for every number-kind position."""

    cases: list[tuple[dict[str, Any], tuple[Any, ...]]] = []
    for check_type, schema in _CHECK_SCHEMAS.items():
        for path in _number_paths(schema):
            cases.append(({"type": check_type, **BASE_CHECKS[check_type]}, path))
    for rule in RULES:
        for key, kind in {**_RULE_BASE, **_RULE_EXTRA.get(rule, {})}.items():
            if kind in ("number", "number?"):
                base = {"type": "manufacturability", "rules": [{"rule": rule}]}
                cases.append((base, ("rules", 0, key)))
    # A parametric sub-check: one number key of the inner check suffices,
    # because the sub-check is validated by the same table.
    cases.append(({"type": "parametric", **BASE_CHECKS["parametric"]}, ("checks", 0, "max")))
    return cases


CASES = _cases()
CASE_IDS = [f"{check['type']}-{'.'.join(str(part) for part in path)}" for check, path in CASES]


def _set(entry: dict[str, Any], path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    entry = copy.deepcopy(entry)
    target = entry
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    return entry


def test_every_check_type_has_a_base_entry_and_the_table_is_not_empty():
    assert len(CASES) > 30
    assert set(BASE_CHECKS) == set(_CHECK_SCHEMAS)
    for check_type, body in BASE_CHECKS.items():
        assert validate_check({"id": "x", "type": check_type, **body}) is None, check_type


SPATIAL = {
    "objects": [
        {"id": "obj.a", "label": "a", "bbox": {"min": [0, 0, 0], "max": [10, 10, 10], "size": [10, 10, 10]}},
        {"id": "obj.b", "label": "b", "bbox": {"min": [20, 0, 0], "max": [30, 10, 10], "size": [10, 10, 10]}},
    ],
    "features": [],
}


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(SPATIAL), encoding="utf-8")
    (run_dir / "diagnostics.json").write_text(json.dumps({"status": "ok", "exports": []}), encoding="utf-8")
    return run_dir


def _evaluate(tmp_path: Path, capsys, checks: list[Any]) -> tuple[int, dict[str, dict[str, Any]]]:
    run_dir = _run_dir(tmp_path)
    requirements = tmp_path / "requirements.yaml"
    # YAML, not JSON: only YAML can state .inf and .nan, as an author could.
    requirements.write_text(yaml.safe_dump({"checks": checks}), encoding="utf-8")
    code = main(["evaluate", str(run_dir), "--requirements", str(requirements)])
    _strict_loads(capsys.readouterr().out)
    _assert_strict_tree(tmp_path)
    payload = _strict_loads((run_dir / "checks.json").read_text(encoding="utf-8"))
    return code, {record["id"]: record for record in payload["checks"]}


WIDTH = {"id": "width", "type": "dimension", "target": "obj.a.bbox.size.x", "equals": 10}


@pytest.mark.parametrize("value", NON_FINITE, ids=NON_FINITE_IDS)
@pytest.mark.parametrize(("base", "path"), CASES, ids=CASE_IDS)
def test_non_finite_number_fails_that_check_alone_naming_the_key(tmp_path, capsys, base, path, value):
    check = _set({"id": "bad", **base}, path, value)

    code, records = _evaluate(tmp_path, capsys, [check, WIDTH])

    assert code == 1
    assert records["width"]["status"] == "pass"
    assert records["bad"]["status"] == "fail"
    assert f"key {path[-1]!r} must be a finite number; got {value!r}" in records["bad"]["error"]
    assert "observed" not in records["bad"]


# A value of each untyped kind holding a non-finite number, and the suffix of
# its location in the error.
UNTYPED = {
    "any": ([1, [2, INF]], "[1][1]"),
    "list": ([1, [2, INF]], "[1][1]"),
    "list?": ([1, [2, INF]], "[1][1]"),
    "pair": ([1, INF], "[1]"),
    "mapping": ({"x": INF}, ".x"),
}


def _walked_cases() -> list[tuple[dict[str, Any], str]]:
    """Values the kind table cannot type: (check, expected location text)."""

    cases = []
    for check_type, schema in _CHECK_SCHEMAS.items():
        for key, kind in {**schema.required, **schema.optional}.items():
            if key in ("description", "note") or key in schema.items or not isinstance(kind, str):
                continue
            if kind in UNTYPED:
                value, suffix = UNTYPED[kind]
                cases.append(({"type": check_type, **BASE_CHECKS[check_type], key: value}, f"key {key!r}{suffix}"))
        for key, item_kind in schema.items.items():
            if item_kind == "mapping":
                cases.append(({"type": check_type, **BASE_CHECKS[check_type], key: [{"w": {"deep": NAN}}]}, f"{key}[0].w.deep"))
    # Lists inside nested key tables and the scalar 'any' key.
    cases.append(
        ({"type": "center_of_mass", "region": {"min": [0, 0, INF], "max": [1, 1, 1]}}, "region: key 'min'[2]")
    )
    cases.append(({"type": "manufacturability", **BASE_CHECKS["manufacturability"], "material": INF}, "key 'material'"))
    return cases


WALKED = _walked_cases()


@pytest.mark.parametrize(("check", "location"), WALKED, ids=[location for _, location in WALKED])
def test_non_finite_number_inside_a_list_or_mapping_is_named(tmp_path, capsys, check, location):
    code, records = _evaluate(tmp_path, capsys, [{"id": "bad", **check}, WIDTH])

    assert code == 1
    assert records["width"]["status"] == "pass"
    assert records["bad"]["status"] == "fail"
    assert f"{location} must be a finite number" in records["bad"]["error"]


def test_walked_keys_cover_the_list_valued_checks():
    locations = " ".join(location for _, location in WALKED)
    for key in ("support", "expected", "apex", "axis", "targets", "between", "params"):
        assert repr(key) in locations or f"{key}[" in locations


def test_unread_annotations_may_hold_any_value():
    check = {"id": "w", "type": "dimension", "target": "x", "equals": 1, "description": INF, "note": [NAN]}

    assert validate_check(check) is None


def test_finite_numbers_are_still_accepted():
    check = {"id": "w", "type": "dimension", "target": "x", "equals": 1e308, "tolerance": 0, "min": -1e308}

    assert validate_check(check) is None


def test_parametric_check_with_a_non_finite_set_runs_no_set(tmp_path, capsys):
    check = {"id": "sweep", "type": "parametric", "params": [{"w": INF}], "checks": [WIDTH]}

    code, records = _evaluate(tmp_path, capsys, [check])

    assert code == 1
    assert "params[0].w must be a finite number; got inf" in records["sweep"]["error"]
    assert not (tmp_path / "run" / "sweeps").exists()


# --- params files ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "location"),
    [
        ("width: .inf\n", "width is inf"),
        ("width: -.inf\n", "width is -inf"),
        ("width: .nan\n", "width is nan"),
        ("arm:\n  length: [1, .inf]\n", "arm.length[1] is inf"),
        ("'a b': {c: .nan}\n", '["a b"].c is nan'),
    ],
)
def test_params_file_with_a_non_finite_number_is_rejected(tmp_path, text, location):
    path = tmp_path / "params.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ParamsFileError) as info:
        load_params(path, required=False)

    assert str(info.value) == f"params file {path}: {location}; a parameter must be a finite number"


def test_run_with_non_finite_params_creates_no_run_directory(tmp_path, capsys):
    (tmp_path / "design.py").write_text("def build(params):\n    return None\n", encoding="utf-8")
    (tmp_path / "params.yaml").write_text("width: .inf\n", encoding="utf-8")
    root = tmp_path / "artifacts"

    code = main(["run", str(tmp_path / "design.py"), "--params", str(tmp_path / "params.yaml"), "--artifact-root", str(root)])

    payload = _strict_loads(capsys.readouterr().out)
    assert code == 1
    assert payload == {
        "status": "error",
        "message": f"params file {tmp_path / 'params.yaml'}: width is inf; a parameter must be a finite number",
    }
    assert not root.exists()


# --- writing -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "location"),
    [
        ({"checks": [{"id": "a"}, {"id": "b", "observed": INF}]}, "checks[1].observed is inf"),
        ({"x": NAN}, "x is nan"),
        ({"objects": {"obj.a": {"bbox.center": (0.0, -INF)}}}, 'objects["obj.a"]["bbox.center"][1] is -inf'),
        ({"rows": [[1, 2], [3, [NAN]]]}, "rows[1][1][0] is nan"),
    ],
)
def test_write_json_refuses_a_non_finite_number_and_names_its_path(tmp_path, payload, location):
    path = tmp_path / "checks.json"
    path.write_text('{"old": true}\n', encoding="utf-8")

    with pytest.raises(ValueError) as info:
        write_json(path, payload)

    assert str(info.value) == f"cannot write {path}: {location}; JSON has no NaN or Infinity"
    assert path.read_text(encoding="utf-8") == '{"old": true}\n'


def test_write_json_still_writes_finite_documents(tmp_path):
    path = tmp_path / "a.json"
    write_json(path, {"b": [1, 2.5, None, True, "inf"], "a": 1e308})

    assert path.read_text(encoding="utf-8") == '{\n  "a": 1e+308,\n  "b": [\n    1,\n    2.5,\n    null,\n    true,\n    "inf"\n  ]\n}\n'


@pytest.mark.parametrize(
    ("value", "found"),
    [
        ({"a": [1, {"b": 2.0}]}, None),
        ([True, False, 0, "nan"], None),
        ([0, NAN], ("[1]", NAN)),
        ({"a": {"b": INF}}, ("a.b", INF)),
        (INF, ("", INF)),
    ],
)
def test_find_non_finite_returns_the_first_location(value, found):
    result = find_non_finite(value)
    if found is None:
        assert result is None
    else:
        assert result is not None
        assert result[0] == found[0]
        assert repr(result[1]) == repr(found[1])


# --- reading -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "text", "location", "hint"),
    [
        ("spatial.json", '{"objects": [{"volume": NaN}]}', "objects[0].volume is NaN", "run `cadx inspect"),
        ("diagnostics.json", '{"params": {"w": Infinity}}', "params.w is Infinity", "re-run the design with `cadx run`"),
        ("checks.json", '{"checks": [-Infinity]}', "checks[0] is -Infinity", "run `cadx evaluate "),
        ("bom.json", '{"rows": [{"unit_cost": 1e999}]}', "rows[0].unit_cost is Infinity", "run `cadx bom "),
        ("bends.json", '{"bends": [{"angle": NaN}]}', "bends[0].angle is NaN", "re-run the design with `cadx run`"),
        ("other.json", '{"a": NaN}', "a is NaN", "re-create it with the cadx command that writes it"),
    ],
)
def test_read_json_rejects_a_non_finite_number_with_its_path_and_a_hint(tmp_path, name, text, location, hint):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ArtifactFileError) as info:
        read_json(path)

    message = str(info.value)
    assert message.startswith(f"{path} is not strict JSON: {location}; an older cadx wrote it, or it was edited; ")
    assert hint in message


def test_evaluate_on_an_old_spatial_json_with_nan_is_a_named_error(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    (run_dir / "spatial.json").write_text('{"objects": [], "assembly": {"center_of_mass": [0, NaN, 0]}}')
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(yaml.safe_dump({"checks": [WIDTH]}), encoding="utf-8")

    code = main(["evaluate", str(run_dir), "--requirements", str(requirements)])

    captured = capsys.readouterr()
    payload = _strict_loads(captured.out)
    assert code == 1
    assert "assembly.center_of_mass[1] is NaN" in payload["message"]
    assert f"run `cadx inspect {run_dir}`" in payload["message"]
    assert captured.err == ""
    assert not (run_dir / "checks.json").exists()


def test_compare_with_an_infinite_value_is_an_input_error_with_exit_2(tmp_path, capsys):
    left = _run_dir(tmp_path)
    right = tmp_path / "right"
    right.mkdir()
    (right / "spatial.json").write_text('{"objects": [{"id": "obj.a", "bbox": {"min": [0, 0, Infinity]}}]}')

    code = main(["compare", str(left), str(right)])

    payload = _strict_loads(capsys.readouterr().out)
    assert code == 2
    assert 'objects[0].bbox.min[2] is Infinity' in payload["message"]


# --- stdout ------------------------------------------------------------------


def test_print_refuses_a_non_finite_number(capsys):
    with pytest.raises(ValueError) as info:
        cli._print({"status": "ok", "deltas": [1.0, NAN]})

    assert str(info.value) == "cannot print the result: deltas[1] is nan; JSON has no NaN or Infinity"
    assert capsys.readouterr().out == ""


def test_a_payload_with_a_non_finite_number_becomes_a_json_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "init_project", lambda path: {"status": "ok", "x": INF})

    code = main(["init"])

    captured = capsys.readouterr()
    assert code == 1
    assert _strict_loads(captured.out) == {
        "status": "error",
        "message": "cannot print the result: x is inf; JSON has no NaN or Infinity",
    }
