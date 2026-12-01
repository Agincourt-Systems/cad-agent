"""CLI input and exit contract (ADR 0061).

Kernel-free: designs publish plain dict geometry, so these run without
build123d work. CLI behavior is exercised through a subprocess, the way an
agent calls ``cadx``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from cadx.files import ParamsFileError, load_params
from cadx.registry import clear_registry, publish, publish_flat, publish_sheet_metal, snapshot_registry


def run_cadx(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


DESIGN = """
from cadx import publish


def build(params):
    width = params.get("width_mm", 80)
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [width, 20, 4]}}, role="final")
"""

REQUIREMENTS = """
checks:
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: {width}
    tolerance: 0.1
"""


# --- params loading ----------------------------------------------------------


def test_load_params_missing_required_file_names_the_path(tmp_path):
    path = tmp_path / "typo.yaml"
    with pytest.raises(ParamsFileError, match="typo.yaml"):
        load_params(path, required=True)


def test_load_params_missing_optional_file_is_no_parameters(tmp_path):
    assert load_params(tmp_path / "params.yaml", required=False) == {}


def test_load_params_empty_file_is_no_parameters(tmp_path):
    path = tmp_path / "params.yaml"
    path.write_text("", encoding="utf-8")
    assert load_params(path, required=True) == {}


def test_load_params_returns_the_mapping(tmp_path):
    path = tmp_path / "params.yaml"
    path.write_text("width_mm: 42\n", encoding="utf-8")
    assert load_params(path, required=True) == {"width_mm": 42}


@pytest.mark.parametrize("text", ["- 1\n- 2\n", "just a string\n", "42\n"])
def test_load_params_rejects_a_non_mapping(tmp_path, text):
    path = tmp_path / "params.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ParamsFileError, match="mapping"):
        load_params(path, required=False)


def test_load_params_rejects_unparsable_yaml(tmp_path):
    path = tmp_path / "params.yaml"
    path.write_text("width_mm: [1, 2\n", encoding="utf-8")
    with pytest.raises(ParamsFileError, match="params.yaml"):
        load_params(path, required=False)


# --- --params on the CLI -----------------------------------------------------


def _assert_params_error(result: subprocess.CompletedProcess[str], fragment: str) -> None:
    assert result.returncode == 1, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert fragment in payload["message"]


def test_run_with_missing_explicit_params_fails_and_creates_no_run(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")

    result = run_cadx(tmp_path, "run", "design.py", "--params", "typo.yaml")

    _assert_params_error(result, "typo.yaml")
    assert not (tmp_path / "artifacts" / "runs" / "0001").exists()


def test_run_without_params_and_no_default_file_still_runs(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")

    result = run_cadx(tmp_path, "run", "design.py")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "ok"


def test_run_without_params_uses_the_default_file(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "params.yaml").write_text("width_mm: 55\n", encoding="utf-8")

    payload = json.loads(run_cadx(tmp_path, "run", "design.py").stdout)

    resolved = (Path(tmp_path / payload["artifact_dir"]) / "params.resolved.yaml").read_text()
    assert "width_mm: 55" in resolved


def test_run_with_a_list_params_file_fails(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "list.yaml").write_text("- 1\n", encoding="utf-8")

    _assert_params_error(run_cadx(tmp_path, "run", "design.py", "--params", "list.yaml"), "list.yaml")


def test_run_with_a_malformed_default_params_file_fails(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "params.yaml").write_text("width_mm: [1\n", encoding="utf-8")

    _assert_params_error(run_cadx(tmp_path, "run", "design.py"), "params.yaml")


def test_loop_with_missing_explicit_params_fails(tmp_path):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "requirements.yaml").write_text(REQUIREMENTS.format(width=80), encoding="utf-8")

    result = run_cadx(tmp_path, "loop", "design.py", "--params", "typo.yaml", "--max-iterations", "1")

    _assert_params_error(result, "typo.yaml")
    assert not (tmp_path / "artifacts" / "runs" / "0001").exists()


# --- evaluate exit code ------------------------------------------------------


@pytest.mark.parametrize(("width", "code", "status"), [(80, 0, "pass"), (99, 1, "fail")])
def test_evaluate_exit_code_follows_the_check_result(tmp_path, width, code, status):
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "requirements.yaml").write_text(REQUIREMENTS.format(width=width), encoding="utf-8")
    run_payload = json.loads(run_cadx(tmp_path, "run", "design.py").stdout)

    result = run_cadx(tmp_path, "evaluate", run_payload["artifact_dir"])

    assert result.returncode == code, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == status
    assert payload["failed"] == ([] if status == "pass" else ["width"])


# --- label validation --------------------------------------------------------


_BOX = {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}}


@pytest.fixture
def clean_registry():
    clear_registry()
    yield
    clear_registry()


def _sheet_part() -> SimpleNamespace:
    return SimpleNamespace(
        developed_length=10.0, folded=dict(_BOX), flat_profile=None, bend_lines=[], bends=[], holes=[]
    )


_PUBLISHERS = {
    "publish": lambda label: publish(label, dict(_BOX)),
    "publish_flat": lambda label: publish_flat(label, None),
    "publish_sheet_metal": lambda label: publish_sheet_metal(label, _sheet_part()),
}

_BAD_LABELS = [
    None,
    7,
    "",
    " plate",
    "plate ",
    "a/b",
    "a\\b",
    ".",
    "..",
    "../escape",
    ".hidden",
    "a.b",
    "nul\x00byte",
    "tab\tchar",
    "new\nline",
    "-plate",
    "plaqueé",
    "x" * 129,
]


@pytest.mark.parametrize("publisher", sorted(_PUBLISHERS))
@pytest.mark.parametrize("label", _BAD_LABELS, ids=repr)
def test_publishers_reject_unsafe_labels(clean_registry, publisher, label):
    with pytest.raises(ValueError, match="invalid"):
        _PUBLISHERS[publisher](label)

    registry = snapshot_registry()
    assert registry["published"] == []
    assert registry.get("flats", []) == []


@pytest.mark.parametrize("publisher", sorted(_PUBLISHERS))
@pytest.mark.parametrize("label", [
        "plate",
        "main_bracket",
        "bracketA",
        "bad2",
        "flexure_clamp_1",
        "x" * 128,
        # Safe as a file name and in obj.<label>, and common in part names.
        "motor-mount",
        "2020_rail",
        "_jig",
    ],)
def test_publishers_accept_safe_labels(clean_registry, publisher, label):
    _PUBLISHERS[publisher](label)


def test_unsafe_label_fails_the_run_at_the_design_line(tmp_path):
    (tmp_path / "design.py").write_text(
        "from cadx import publish\n\n\ndef build(params):\n"
        "    publish('../escape', {'bbox': {'min': [0, 0, 0], 'max': [1, 1, 1]}})\n",
        encoding="utf-8",
    )

    result = run_cadx(tmp_path, "run", "design.py")

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert any("invalid" in error["message"] for error in payload["errors"])
    assert not list(tmp_path.rglob("escape*"))
