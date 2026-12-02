"""A run artifact that is not a JSON object is a named input error (LOG D7).

A ``spatial.json`` truncated by a killed run, or a hand-edited
``diagnostics.json``, used to escape ``files.read_json`` as
``json.JSONDecodeError``, ``UnicodeDecodeError``, or (for a top-level list)
an ``AttributeError`` later, and each command printed a traceback. Now
``read_json`` raises :class:`cadx.files.ArtifactFileError` naming the path
and the reason, and every command reports it as JSON without a traceback:
exit 1, except ``compare``, whose input errors exit 2 (ADR 0065).
Kernel-free: every reader fails before any geometry is touched.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.apexmesh import build_plan
from cadx.cli import main
from cadx.files import ArtifactFileError, read_json


CORRUPT = {
    "truncated": (b'{"objects": [', "is not valid JSON: Expecting value: line 1 column 14"),
    "empty": (b"", "is not valid JSON: the file is empty"),
    "blank": (b" \n", "is not valid JSON: the file is empty"),
    "not_utf8": (b'\xff\xfe{"a": 1}', "is not UTF-8 text"),
    "list": (b"[]", "is malformed: the top level is a list, not an object"),
    "null": (b"null", "is malformed: the top level is null, not an object"),
    "number": (b"3", "is malformed: the top level is a number, not an object"),
    "string": (b'"x"', "is malformed: the top level is a string, not an object"),
}
GOOD = {
    "spatial.json": {"objects": [], "features": []},
    "diagnostics.json": {"status": "ok", "exports": []},
    "checks.json": {"checks": []},
}


def _run_dir(path: Path, corrupt: str | None = None, content: bytes = b"") -> Path:
    path.mkdir()
    for name, payload in GOOD.items():
        (path / name).write_text(json.dumps(payload), encoding="utf-8")
    if corrupt is not None:
        (path / corrupt).write_bytes(content)
    return path


@pytest.mark.parametrize("case", sorted(CORRUPT))
def test_read_json_names_the_path_and_the_reason(tmp_path, case):
    content, reason = CORRUPT[case]
    path = tmp_path / "spatial.json"
    path.write_bytes(content)

    with pytest.raises(ArtifactFileError) as info:
        read_json(path)

    assert str(info.value).startswith(f"{path} ")
    assert reason in str(info.value)
    assert isinstance(info.value, ValueError)


def test_read_json_returns_an_object(tmp_path):
    path = tmp_path / "a.json"
    path.write_text('{"a": [1, 2.5, null]}', encoding="utf-8")

    assert read_json(path) == {"a": [1, 2.5, None]}


def test_missing_file_is_not_an_artifact_error(tmp_path):
    # ADR 0078 and RunDirectoryError define the missing-file contract.
    with pytest.raises(FileNotFoundError):
        read_json(tmp_path / "absent.json")


# (command, artifact it reads, expected exit code)
COMMANDS = [
    ("evaluate", "spatial.json", 1),
    ("inspect", "diagnostics.json", 1),
    ("render", "spatial.json", 1),
    ("shots", "diagnostics.json", 1),
    ("bom", "diagnostics.json", 1),
    ("bom", "spatial.json", 1),
    ("compare", "spatial.json", 2),
    ("compare", "checks.json", 2),
]


@pytest.mark.parametrize("case", ["truncated", "empty", "not_utf8", "list"])
@pytest.mark.parametrize(("command", "artifact", "code"), COMMANDS, ids=[f"{c}-{a}" for c, a, _ in COMMANDS])
def test_cli_reports_a_corrupt_artifact_without_a_traceback(tmp_path, capsys, command, artifact, code, case):
    content, reason = CORRUPT[case]
    run_dir = _run_dir(tmp_path / "run", artifact, content)
    if command == "evaluate":
        requirements = tmp_path / "requirements.yaml"
        requirements.write_text(
            "checks:\n  - {id: w, type: dimension, target: obj.x.bbox.size.x, equals: 1}\n", encoding="utf-8"
        )
        argv = [command, str(run_dir), "--requirements", str(requirements)]
    elif command == "compare":
        argv = [command, str(_run_dir(tmp_path / "other")), str(run_dir)]
    else:
        argv = [command, str(run_dir)]

    exit_code = main(argv)

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == code
    assert payload["status"] == "error"
    assert payload["message"].startswith(f"{run_dir / artifact} ")
    assert reason in payload["message"]
    assert captured.err == ""


def test_evaluate_with_corrupt_spatial_leaves_no_result(tmp_path, capsys):
    # ADR 0078 decision 7: an unreadable spatial.json leaves no checks.json.
    run_dir = _run_dir(tmp_path / "run", "spatial.json", b"[]")
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text("checks:\n  - {id: w, type: topology, target: obj.x.faces, equals: 1}\n", encoding="utf-8")

    assert main(["evaluate", str(run_dir), "--requirements", str(requirements)]) == 1

    assert not (run_dir / "checks.json").exists()
    assert "is malformed" in json.loads(capsys.readouterr().out)["message"]


def _evaluate_one(tmp_path: Path, capsys, check: str, corrupt: str, content: bytes, code: int = 1) -> dict:
    run_dir = _run_dir(tmp_path / "run", corrupt, content)
    (run_dir / "spatial.json").write_text(
        json.dumps(
            {
                "objects": [
                    {"id": "obj.a", "label": "a", "bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}},
                    {"id": "obj.b", "label": "b", "bbox": {"min": [5, 0, 0], "max": [6, 1, 1]}},
                ],
                "features": [],
            }
        ),
        encoding="utf-8",
    )
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(f"checks:\n  - {check}\n", encoding="utf-8")
    assert main(["evaluate", str(run_dir), "--requirements", str(requirements)]) == code
    capsys.readouterr()
    return json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"][0]


@pytest.mark.parametrize("case", ["truncated", "list"])
def test_bend_check_with_corrupt_bend_table_fails_alone_with_the_named_message(tmp_path, capsys, case):
    content, reason = CORRUPT[case]
    record = _evaluate_one(tmp_path, capsys, "{id: b, type: bend, count: 0}", "bends.json", content)

    assert record["status"] == "fail"
    assert record["error"].startswith("no bend table: ")
    assert str(tmp_path / "run" / "bends.json") in record["error"]
    assert reason in record["error"]


def test_exact_clearance_with_corrupt_diagnostics_fails_alone_with_the_named_message(tmp_path, capsys):
    check = "{id: c, type: clearance, between: [obj.a, obj.b], method: exact, min: 1}"
    record = _evaluate_one(tmp_path, capsys, check, "diagnostics.json", b'{"exports": [')

    assert record["status"] == "fail"
    assert str(tmp_path / "run" / "diagnostics.json") in record["error"]
    assert "is not valid JSON" in record["error"]


def test_interference_with_corrupt_diagnostics_names_the_file_in_its_fallback(tmp_path, capsys):
    check = "{id: i, type: interference, between: [obj.a, obj.b]}"
    record = _evaluate_one(tmp_path, capsys, check, "diagnostics.json", b"[]", code=0)

    assert record["status"] == "pass"
    assert str(tmp_path / "run" / "diagnostics.json") in json.dumps(record)
    assert "is malformed" in json.dumps(record)


@pytest.mark.parametrize("artifact", ["diagnostics.json", "checks.json"])
def test_publish_plan_names_a_corrupt_artifact(tmp_path, artifact):
    # The publish command reports a ValueError from build_plan as JSON, exit 1.
    run_dir = _run_dir(tmp_path / "run", artifact, b"{")

    with pytest.raises(ArtifactFileError) as info:
        build_plan(run_dir)

    assert str(run_dir / artifact) in str(info.value)
