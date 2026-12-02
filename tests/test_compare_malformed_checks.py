"""``cadx compare`` on a malformed ``checks.json``: a named error, no traceback.

A ``checks`` value that is not a list (``null`` included), or a top level that
is not an object, used to escape as a ``TypeError``/``AttributeError``. Check
ids are dict keys that are sorted together and printed as JSON object keys,
so an id that is not a string, or an id used twice (one status would hide the
other), is an error too. Each raises ``ValueError`` naming the run's
``checks.json`` and the key, as ``_read_spatial`` does for ``spatial.json``,
and the CLI prints it as a JSON error with exit 2.
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from cadx import cli
from cadx.compare import compare_runs

_SPATIAL = {"objects": [{"id": "obj.plate"}], "features": []}


def _run(path: Path, checks_payload) -> Path:
    path.mkdir()
    (path / "spatial.json").write_text(json.dumps(_SPATIAL), encoding="utf-8")
    (path / "checks.json").write_text(json.dumps(checks_payload), encoding="utf-8")
    return path


def _good():
    return {"checks": [{"id": "width", "type": "dimension", "status": "pass"}]}


def _runs(tmp_path, bad_payload, bad_side="right"):
    bad = _run(tmp_path / "bad_run", bad_payload)
    good = _run(tmp_path / "good_run", _good())
    return (bad, good) if bad_side == "left" else (good, bad)


@pytest.mark.parametrize("value", [None, {"id": "width"}, "width", 3, True])
@pytest.mark.parametrize("bad_side", ["left", "right"])
def test_checks_that_is_not_a_list_names_the_file_and_key(tmp_path, value, bad_side):
    runs = _runs(tmp_path, {"checks": value}, bad_side)

    with pytest.raises(ValueError) as info:
        compare_runs(*runs)

    message = str(info.value)
    assert str(tmp_path / "bad_run" / "checks.json") in message
    assert str(tmp_path / "good_run") not in message
    assert '"checks"' in message and "list" in message


@pytest.mark.parametrize("payload", [[_good()], "pass", None, 3])
def test_top_level_that_is_not_an_object_names_the_file(tmp_path, payload):
    with pytest.raises(ValueError) as info:
        compare_runs(*_runs(tmp_path, payload))

    assert str(tmp_path / "bad_run" / "checks.json") in str(info.value)
    assert "object" in str(info.value)


def test_integer_check_id_compares_as_its_decimal_string(tmp_path):
    # YAML reads ``id: 7`` as an integer, and cadx evaluate writes it as one,
    # so compare must read such a checks.json.
    left = _run(tmp_path / "left", {"checks": [{"id": 7, "status": "fail"}, {"id": 8, "status": "pass"}]})
    right = _run(tmp_path / "right", {"checks": [{"id": 7, "status": "pass"}, {"id": "nine", "status": "pass"}]})

    checks = compare_runs(left, right)["changes"]["checks"]

    assert checks == {"changed": {"7": {"left": "fail", "right": "pass"}}, "added": ["nine"], "removed": ["8"]}


def test_integer_id_and_the_same_text_are_one_id_used_twice(tmp_path):
    payload = {"checks": [{"id": 7, "status": "fail"}, {"id": "7", "status": "pass"}]}

    with pytest.raises(ValueError) as info:
        compare_runs(*_runs(tmp_path, payload))

    assert '"checks"[1] repeats the id \'7\' of "checks"[0]' in str(info.value)


@pytest.mark.parametrize("check_id", [None, True, 7.5, ["width"], {"name": "width"}])
def test_check_id_that_is_not_a_string_or_integer_names_its_index(tmp_path, check_id):
    payload = {"checks": _good()["checks"] + [{"id": check_id, "status": "fail"}]}

    with pytest.raises(ValueError) as info:
        compare_runs(*_runs(tmp_path, payload))

    message = str(info.value)
    assert str(tmp_path / "bad_run" / "checks.json") in message
    assert '"checks"[1]' in message and '"id"' in message


def test_duplicate_check_id_names_both_entries(tmp_path):
    # Keeping either status would hide the other: a fail -> pass change of
    # the dropped entry would not be reported.
    payload = {"checks": [
        {"id": "width", "status": "fail"}, {"id": "height", "status": "pass"}, {"id": "width", "status": "pass"},
    ]}

    with pytest.raises(ValueError) as info:
        compare_runs(*_runs(tmp_path, payload))

    message = str(info.value)
    assert str(tmp_path / "bad_run" / "checks.json") in message
    assert "'width'" in message and '"checks"[0]' in message and '"checks"[2]' in message


@pytest.mark.parametrize("entry", [None, "width", ["width"], {"status": "fail"}])
def test_check_entry_that_is_not_a_record_with_an_id_is_skipped(tmp_path, entry):
    # cadx evaluate never writes such an entry (it names one without an id
    # check[<position>]); it cannot be paired, so it is skipped as before.
    payload = {"checks": _good()["checks"] + [entry]}

    result = compare_runs(*_runs(tmp_path, payload))

    assert result["changes"]["checks"] == {"changed": {}, "added": [], "removed": []}
    assert result["summary"]["identical"] is True


def test_absent_checks_key_compares_as_no_checks(tmp_path):
    result = compare_runs(*_runs(tmp_path, {}))

    assert result["changes"]["checks"] == {"changed": {}, "added": [], "removed": ["width"]}


def test_cli_compare_with_null_checks_is_a_json_error_with_exit_2(tmp_path):
    good, bad = _runs(tmp_path, {"checks": None})
    stdout, stderr = io.StringIO(), io.StringIO()

    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(["compare", str(good), str(bad)])

    assert code == 2
    payload = json.loads(stdout.getvalue())
    assert payload["status"] == "error"
    assert str(bad / "checks.json") in payload["message"] and '"checks"' in payload["message"]
    assert stderr.getvalue() == ""
