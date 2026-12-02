"""``cadx compare`` on a malformed ``spatial.json``: a named error, no traceback.

A ``null`` or other non-list ``objects`` or ``features`` value, or a list
entry that is not a record with a string ``id``, used to escape as a
``TypeError``/``KeyError``. ``compare_runs`` now raises ``ValueError`` naming
the run's ``spatial.json`` and the key, and the CLI turns that into a JSON
error with exit 2.
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from cadx import cli
from cadx.compare import compare_runs


def _good_spatial():
    return {
        "objects": [{"id": "obj.plate", "bbox": {"min": [0, 0, 0], "max": [1, 1, 1], "size": [1, 1, 1]}}],
        "features": [{"id": "feat.hole", "kind": "cylindrical_hole", "diameter": 5.0}],
    }


def _write(path: Path, spatial) -> Path:
    path.mkdir()
    (path / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    return path


@pytest.mark.parametrize("key", ["objects", "features"])
@pytest.mark.parametrize("value", [None, {"id": "x"}, "obj.plate", 3, True])
@pytest.mark.parametrize("bad_side", ["left", "right"])
def test_non_list_objects_or_features_names_the_run_and_key(tmp_path, key, value, bad_side):
    bad = _write(tmp_path / "bad_run", {**_good_spatial(), key: value})
    good = _write(tmp_path / "good_run", _good_spatial())
    runs = (bad, good) if bad_side == "left" else (good, bad)

    with pytest.raises(ValueError) as info:
        compare_runs(*runs)

    message = str(info.value)
    assert str(bad / "spatial.json") in message
    assert str(good) not in message
    assert f'"{key}"' in message and "list" in message


def _compare_with_extra_entry(tmp_path, key, entry):
    spatial = _good_spatial()
    spatial[key] = spatial[key] + [entry]
    bad = _write(tmp_path / "bad_run", spatial)
    return bad, compare_runs(_write(tmp_path / "good_run", _good_spatial()), bad)


_NOT_A_RECORD_WITH_AN_ID = [None, "feat.hole", ["id"], {"kind": "cylindrical_hole"}]
_ID_NOT_A_STRING = [{"id": None}, {"id": 7}, {"id": ["feat", "hole"]}]


@pytest.mark.parametrize("entry", _NOT_A_RECORD_WITH_AN_ID + _ID_NOT_A_STRING)
def test_object_entry_without_a_string_id_names_its_index(tmp_path, entry):
    with pytest.raises(ValueError) as info:
        _compare_with_extra_entry(tmp_path, "objects", entry)

    message = str(info.value)
    assert str(tmp_path / "bad_run" / "spatial.json") in message
    assert '"objects"[1]' in message and '"id"' in message


@pytest.mark.parametrize("entry", _ID_NOT_A_STRING)
def test_feature_entry_whose_id_is_not_a_string_names_its_index(tmp_path, entry):
    with pytest.raises(ValueError) as info:
        _compare_with_extra_entry(tmp_path, "features", entry)

    message = str(info.value)
    assert str(tmp_path / "bad_run" / "spatial.json") in message
    assert '"features"[1]' in message and '"id"' in message


@pytest.mark.parametrize("entry", _NOT_A_RECORD_WITH_AN_ID)
def test_feature_entry_without_an_id_is_skipped_as_before(tmp_path, entry):
    # ADR 0065 skips a feature it cannot pair; only an id that is present but
    # cannot be a sorted dict key is an error.
    _, result = _compare_with_extra_entry(tmp_path, "features", entry)

    assert result["summary"]["identical"] is True


def test_top_level_that_is_not_an_object_names_the_run(tmp_path):
    bad = _write(tmp_path / "bad_run", [_good_spatial()])
    good = _write(tmp_path / "good_run", _good_spatial())

    with pytest.raises(ValueError) as info:
        compare_runs(bad, good)

    assert str(bad / "spatial.json") in str(info.value)


def test_absent_objects_and_features_still_compare_as_empty(tmp_path):
    left = _write(tmp_path / "left", {})
    right = _write(tmp_path / "right", {"units": "mm"})

    result = compare_runs(left, right)

    assert result["summary"]["identical"] is True
    assert result["changes"]["objects"] == {}
    assert result["changes"]["features"] == {"added": [], "removed": [], "changed": {}, "renumbered": {}}


def test_cli_compare_with_null_features_is_a_json_error_with_exit_2(tmp_path):
    bad = _write(tmp_path / "bad_run", {**_good_spatial(), "features": None})
    good = _write(tmp_path / "good_run", _good_spatial())
    stdout, stderr = io.StringIO(), io.StringIO()

    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(["compare", str(good), str(bad)])

    assert code == 2
    payload = json.loads(stdout.getvalue())
    assert payload["status"] == "error"
    assert str(bad / "spatial.json") in payload["message"] and '"features"' in payload["message"]
    assert stderr.getvalue() == ""
