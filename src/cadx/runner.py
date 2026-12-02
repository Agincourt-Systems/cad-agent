"""Execution pipeline for CAD design source files.

The runner treats design files as executable Python and records enough context
for an agent to reproduce or diagnose every run: source snapshot, resolved
parameters, publications, feature metadata, runtime errors, and optional CAD
exports.

This module holds process control: loading and executing the design, and the
subprocess that ``run_design`` spawns. The worker's processing stages live in
``placement``, ``mass``, ``normalize``, and ``exports`` (ADR 0067).
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from cadx.files import load_params, next_run_dir, read_json, write_json, write_yaml
from cadx.registry import clear_registry, publish, snapshot_registry


class DesignFileError(ValueError):
    """The design path is missing or is not a regular file.

    An input error, like :class:`cadx.files.ParamsFileError`: the CLI reports
    it as a JSON error without a traceback (ADR 0061 convention).
    """


def check_design_file(source: Path) -> None:
    """Raise :class:`DesignFileError` unless ``source`` is a regular file.

    The message is ``design file not found: <source>`` with the path as given.
    """

    if not source.is_file():
        raise DesignFileError(f"design file not found: {source}")


def _build123d_version() -> str | None:
    """Return the installed build123d version without importing build123d.

    Importing it costs about 2 s, which a run of plain dict geometry must not
    pay (ADR 0077). When the design already imported it, its ``__version__``
    is used, exactly as before; otherwise the distribution metadata, which
    equals ``__version__`` for a regular install. None when not installed.
    """

    module = sys.modules.get("build123d")
    if module is not None:
        return getattr(module, "__version__", None)
    try:
        return importlib.metadata.version("build123d")
    except importlib.metadata.PackageNotFoundError:
        return None


def runtime_metadata() -> dict[str, Any]:
    """Capture runtime versions that affect reproducibility."""

    build123d_version = _build123d_version()
    return {
        "python_version": sys.version.split()[0],
        "build123d_version": build123d_version,
    }



def _load_module(source_path: Path) -> ModuleType:
    """Load the design source as an isolated Python module."""

    module_name = f"_cadx_design_{source_path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, source_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load design source {source_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module



def execute_design(source_path: Path, params: dict[str, Any]) -> dict[str, Any]:
    """Execute source and return the raw registry snapshot."""

    clear_registry()
    module = _load_module(source_path)
    build = getattr(module, "build", None)
    result = build(params) if callable(build) else None

    registry = snapshot_registry()
    if result is not None and not registry["published"]:
        publish("result", result, role="final")
        registry = snapshot_registry()
    return registry



def _stream_text(stream: str | bytes | None) -> str:
    """Normalize subprocess output streams to text for diagnostics."""

    if stream is None:
        return ""
    if isinstance(stream, bytes):
        return stream.decode(errors="replace")
    return stream



def _base_diagnostics(source_path: Path, params: dict[str, Any]) -> dict[str, Any]:
    """Create the common diagnostic envelope for parent-authored failures."""

    return {
        "schema_version": "1.0",
        "units": "mm",
        "runtime": runtime_metadata(),
        "source": str(source_path),
        "params": params,
        "published": [],
        "features": [],
        "part_meta": [],
        "warnings": [],
        "exports": [],
    }



def _write_worker_failure(
    run_dir: Path,
    source_path: Path,
    params: dict[str, Any],
    status: str,
    error_type: str,
    message: str,
    stdout: str = "",
    stderr: str = "",
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Write diagnostics when the parent cannot rely on worker output."""

    diagnostics = {
        **_base_diagnostics(source_path, params),
        "status": status,
        "errors": [{"type": error_type, "message": message, "traceback": ""}],
        "captured_stdout": stdout,
        "captured_stderr": stderr,
    }
    if timeout_seconds is not None:
        diagnostics["timeout_seconds"] = timeout_seconds
    write_json(run_dir / "diagnostics.json", diagnostics)
    return diagnostics



def _attach_captured_streams(run_dir: Path, stdout: str, stderr: str) -> dict[str, Any]:
    """Add worker stdout/stderr to diagnostics without changing semantics."""

    diagnostics_path = run_dir / "diagnostics.json"
    diagnostics = read_json(diagnostics_path)
    diagnostics["captured_stdout"] = stdout
    diagnostics["captured_stderr"] = stderr
    write_json(diagnostics_path, diagnostics)
    return diagnostics



def _payload_from_diagnostics(run_id: str, run_dir: Path, diagnostics: dict[str, Any]) -> dict[str, Any]:
    """Build the compact CLI payload from diagnostic facts."""

    return {
        "run_id": run_id,
        "status": diagnostics["status"],
        "artifact_dir": str(run_dir),
        "published": [obj["label"] for obj in diagnostics.get("published", [])],
        "errors": diagnostics.get("errors", []),
    }



def run_design(
    source: Path,
    params_path: Path,
    artifact_root: Path,
    timeout_seconds: float = 30,
    import_dir: Path | None = None,
    params_required: bool = False,
) -> dict[str, Any]:
    """Run a design source and create a numbered artifact directory.

    ``import_dir`` is the directory placed first on the worker's ``sys.path`` so
    the design can import sibling modules. It defaults to the source's own
    directory; a caller that runs a copied snapshot (the parametric sweep) passes
    the original design directory, because the copy's directory holds no
    siblings. Returns the compact run payload (``run_id``, ``status``,
    ``artifact_dir``, ``published``, ``errors``).

    ``params_required`` is True when the user named ``params_path``
    explicitly. Raises :class:`cadx.files.ParamsFileError` before any run
    directory is created when that file is missing, or when the params file
    is not a YAML mapping (ADR 0061). Raises :class:`DesignFileError`, also
    before any run directory exists, when ``source`` is not a regular file.
    """

    check_design_file(source)
    source_path = source.resolve()
    import_path = (import_dir or source_path.parent).resolve()
    params = load_params(params_path, required=params_required)
    run_id, run_dir = next_run_dir(artifact_root)
    run_dir.mkdir(parents=True, exist_ok=False)

    shutil.copy2(source_path, run_dir / "source_snapshot.py")
    write_yaml(run_dir / "params.resolved.yaml", params)

    try:
        completed = subprocess.run(
            [sys.executable, "-m", "cadx.worker", str(source_path), str(run_dir), "--import-dir", str(import_path)],
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        diagnostics = _write_worker_failure(
            run_dir,
            source_path,
            params,
            "timeout",
            "TimeoutExpired",
            f"design execution exceeded {timeout_seconds} seconds",
            _stream_text(exc.output),
            _stream_text(exc.stderr),
            timeout_seconds,
        )
        return _payload_from_diagnostics(run_id, run_dir, diagnostics)

    stdout = _stream_text(completed.stdout)
    stderr = _stream_text(completed.stderr)
    if not (run_dir / "diagnostics.json").exists():
        diagnostics = _write_worker_failure(
            run_dir,
            source_path,
            params,
            "error",
            "WorkerFailed",
            f"worker exited with {completed.returncode} before writing diagnostics",
            stdout,
            stderr,
        )
        return _payload_from_diagnostics(run_id, run_dir, diagnostics)

    diagnostics = _attach_captured_streams(run_dir, stdout, stderr)
    return _payload_from_diagnostics(run_id, run_dir, diagnostics)
