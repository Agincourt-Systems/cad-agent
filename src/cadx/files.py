"""Filesystem utilities for the harness.

This module centralizes file writes so command implementations stay focused on
CAD semantics. All writes are explicit and confined to the project directory or
the run directory selected by the user.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml


STARTER_DESIGN = """\
from build123d import *
from cadx import publish, publish_feature


def build(params):
    width = params.get("width_mm", 80)
    height = params.get("height_mm", 20)
    thickness = params.get("thickness_mm", 4)

    with BuildPart() as plate:
        with BuildSketch():
            Rectangle(width, height)
            with GridLocations(width - 20, 0, 2, 1):
                Circle(3, mode=Mode.SUBTRACT)
        extrude(amount=thickness)

    publish("plate", plate.part, role="final")
    publish_feature("mount_hole_left", kind="cylindrical_hole", diameter=6, center=[-30, 0, thickness / 2])
    publish_feature("mount_hole_right", kind="cylindrical_hole", diameter=6, center=[30, 0, thickness / 2])
    return plate.part
"""

STARTER_PARAMS = """\
width_mm: 80
height_mm: 20
thickness_mm: 4
"""

STARTER_REQUIREMENTS = """\
units: mm
checks:
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: 80
    tolerance: 0.2
  - id: mount_holes
    type: feature_count
    kind: cylindrical_hole
    equals: 2
  - id: mount_hole_diameter
    type: feature_dimension
    selector:
      kind: cylindrical_hole
    property: diameter
    equals: 6
    tolerance: 0.1
"""


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write deterministic, pretty JSON for agent and human readers."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class ArtifactFileError(ValueError):
    """A JSON artifact exists but is not a JSON object (truncated, empty, edited).

    An input error, like :class:`RunDirectoryError`: the CLI reports it as a
    JSON error without a traceback. A missing file is not this error.
    """


def _json_type_name(value: Any) -> str:
    """The JSON name of a parsed top-level value, for error messages."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (int, float)):
        return "a number"
    return "a string" if isinstance(value, str) else "a list"


def read_json(path: Path) -> dict[str, Any]:
    """Read the JSON object stored at ``path``.

    Raises ``FileNotFoundError`` when the file does not exist, and
    :class:`ArtifactFileError`, whose message starts with ``path``, when the
    file is not UTF-8, is empty, does not parse (the decoder's line and
    column are kept), or holds a top-level value other than an object.
    """

    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ArtifactFileError(f"{path} is not UTF-8 text: {exc}") from exc
    if not text.strip():
        raise ArtifactFileError(f"{path} is not valid JSON: the file is empty")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ArtifactFileError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ArtifactFileError(f"{path} is malformed: the top level is {_json_type_name(payload)}, not an object")
    return payload


def load_yaml(path: Path) -> dict[str, Any]:
    """Load YAML and normalize empty files to an empty mapping."""

    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


class ParamsFileError(ValueError):
    """A design parameters file is missing (when required) or not a YAML mapping."""


def load_params(path: Path, *, required: bool) -> dict[str, Any]:
    """Load a design parameters file (ADR 0061).

    ``required`` is True when the user named the file explicitly; a missing
    file is then an error rather than "no parameters". An empty file is an
    empty mapping. Raises :class:`ParamsFileError`, whose message names
    ``path``, when a required file is missing, the YAML does not parse, or the
    document is not a mapping.
    """

    if not path.exists():
        if required:
            raise ParamsFileError(f"params file not found: {path}")
        return {}
    try:
        params = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ParamsFileError(f"params file {path} is not valid YAML: {exc}") from exc
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ParamsFileError(
            f"params file {path} must contain a YAML mapping, not {type(params).__name__}"
        )
    return params


class RequirementsFileError(ValueError):
    """A requirements file is missing, unreadable, or defines nothing to check (ADR 0069)."""


def load_requirements(path: Path) -> dict[str, Any]:
    """Load a requirements file as a YAML mapping (ADR 0069).

    Unlike a params file there is no optional default: a missing file is an
    error, and so is an empty one, because a gate with nothing to check must
    not pass. Raises :class:`RequirementsFileError`, whose message names
    ``path``, when the file does not exist, does not parse, is empty, or is
    not a mapping. The top-level keys are judged by the evaluator.
    """

    if not path.exists():
        raise RequirementsFileError(f"requirements file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RequirementsFileError(f"requirements file {path} could not be read: {exc}") from exc
    try:
        requirements = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RequirementsFileError(f"requirements file {path} is not valid YAML: {exc}") from exc
    if requirements is None:
        raise RequirementsFileError(f"requirements file {path} is empty; it defines no checks")
    if not isinstance(requirements, dict):
        raise RequirementsFileError(
            f"requirements file {path} must contain a YAML mapping, not {type(requirements).__name__}"
        )
    return requirements


class RunDirectoryError(ValueError):
    """A run directory, or an artifact a command reads from it, is missing.

    An input error, like :class:`ParamsFileError`: the CLI reports it as a
    JSON error without a traceback (ADR 0061 convention).
    """


def check_run_dir(run_dir: Path, required: tuple[str, ...] = ()) -> None:
    """Raise :class:`RunDirectoryError` unless ``run_dir`` can be read.

    ``run_dir`` must be a directory (message ``run directory not found:
    PATH``, the path as given) holding each file named in ``required``
    (message ``run directory PATH has no NAME``, for the first one missing).
    Checked before a command writes anything, so a typo in the path creates
    nothing on disk.
    """

    if not run_dir.is_dir():
        raise RunDirectoryError(f"run directory not found: {run_dir}")
    for name in required:
        if not (run_dir / name).is_file():
            raise RunDirectoryError(f"run directory {run_dir} has no {name}")


def write_yaml(path: Path, payload: dict[str, Any]) -> None:
    """Write resolved YAML in a stable key order."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")


def next_run_dir(artifact_root: Path) -> tuple[str, Path]:
    """Return the next zero-padded run id and directory path."""

    artifact_root.mkdir(parents=True, exist_ok=True)
    existing = [
        int(path.name)
        for path in artifact_root.iterdir()
        if path.is_dir() and path.name.isdigit()
    ]
    run_id = f"{(max(existing) + 1) if existing else 1:04d}"
    return run_id, artifact_root / run_id


def _write_if_missing(path: Path, content: str) -> bool:
    """Create a starter file without overwriting agent/user work."""

    if path.exists():
        return False
    path.write_text(content, encoding="utf-8")
    return True


def init_project(project_dir: Path) -> dict[str, Any]:
    """Create starter files for an agent-editable CAD project."""

    created = [
        name
        for name, content in {
            "design.py": STARTER_DESIGN,
            "params.yaml": STARTER_PARAMS,
            "requirements.yaml": STARTER_REQUIREMENTS,
        }.items()
        if _write_if_missing(project_dir / name, content)
    ]
    return {"status": "ok", "created": created}
