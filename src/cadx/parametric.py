"""Parameter-set runs behind the ``parametric`` check (ADRs 0039, 0058, 0070).

The aggregation over sets stays in ``cadx.evaluate`` because it evaluates each
set's sub-checks through the evaluator's per-check boundary (ADR 0076).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

from cadx.files import read_json, write_yaml


def check_snapshot(run_dir: Path) -> None:
    """Raise :class:`cadx.runner.DesignFileError` unless the run has a ``source_snapshot.py``.

    Every set re-runs that snapshot, so without it no set can run. The caller
    checks before it clears or creates the sweep directory, so a run that cannot
    be swept is left exactly as it was (D8, LOG 2026-12-01). The message is the
    one :func:`run_param_set` would raise: ``design file not found: <path>``.
    """

    from cadx.runner import check_design_file

    check_design_file(run_dir / "source_snapshot.py")


def run_param_set(
    run_dir: Path, params: dict[str, Any], sweep_root: Path, timeout: float
) -> tuple[Path, str, list[dict[str, Any]]]:
    """Re-run the design's source snapshot with the full parameter mapping ``params``.

    The swept design is the run's own ``source_snapshot.py``, so the geometry the
    sweep evaluates matches the geometry the original run produced. The snapshot
    sits alone in the artifact directory, so its imports resolve against the
    original design directory recorded as ``source`` in the run's diagnostics.
    Returns the parameter set's run directory, its run status, and the worker's
    error records (empty on success).
    """

    from cadx.runner import run_design

    import_dir = None
    try:
        import_dir = Path(read_json(run_dir / "diagnostics.json")["source"]).parent
    except Exception:  # pragma: no cover - runs made by cadx always record source
        pass
    params_path = sweep_root / "params.yaml"
    write_yaml(params_path, params)
    payload = run_design(run_dir / "source_snapshot.py", params_path, sweep_root, timeout, import_dir)
    return Path(payload["artifact_dir"]), payload["status"], payload.get("errors", [])


def recorded_params(run_dir: Path) -> dict[str, Any] | None:
    """Return the parameters the run executed with, or ``None`` if unrecorded.

    ``params.resolved.yaml`` is written before the worker starts and is what
    the worker hands the design, so it is the run's parameter record (ADR
    0058). A directory without it, or with a file that is not a mapping, gives
    ``None``; the caller then runs each set with its own parameters only.
    """

    path = run_dir / "params.resolved.yaml"
    if not path.exists():
        return None
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if loaded is None:
        return {}
    return loaded if isinstance(loaded, dict) else None


def overlay_params(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Return ``base`` with a parametric set's ``overlay`` applied (ADR 0070).

    Where both values are mappings they merge key by key, to any depth; any
    other overlay value (scalar, list, ``None``, or a different type) replaces
    the base value whole. A set therefore cannot remove a key. The result is a
    deep copy: ``base`` is the recorded ``base_params`` shared by every set.
    """

    merged = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = overlay_params(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def joint_limit_violations(set_run_dir: Path) -> list[dict[str, Any]]:
    """Return a swept run's declared joint-limit violations (ADR 0039, D-009).

    Reads the set's ``diagnostics.json`` for ``mate_out_of_range`` warnings — the
    machine-visible record ADR 0025 already emits when a pose sits outside its
    declared ``angle_range`` / ``travel_range``. Each violation keeps the mate
    ``label`` and the warning ``message`` (which already names the pose value and
    the declared range), so a failing set report points straight at the joint
    that overshot. A run with no diagnostics degrades to "no violations": the
    absence of the warning file is not itself a limit violation.
    """

    try:
        diagnostics = read_json(set_run_dir / "diagnostics.json")
    except Exception:
        return []
    return [
        {"label": warning.get("label"), "message": warning.get("message")}
        for warning in diagnostics.get("warnings", [])
        if warning.get("type") == "mate_out_of_range"
    ]


def sweep_dir_name(check_id: Any) -> str:
    """Map a check id to one safe directory name under ``sweeps/``.

    The sweep directory is deleted and recreated on every evaluation, and a
    check id is free text from ``requirements.yaml``. Used as a path, an id of
    ``..`` deletes the run directory and an absolute id deletes that path.
    Every character outside ``[A-Za-z0-9._-]`` becomes ``_``, and a name made
    only of dots is prefixed, so the result is always a single component that
    stays inside ``sweeps/``. Ordinary ids are unchanged. Two ids that differ
    only in replaced characters share a directory; sweeps run one at a time
    and each is read before the next starts, so only the leftover artifacts
    of the earlier one are lost.
    """

    name = re.sub(r"[^A-Za-z0-9._-]", "_", str(check_id))
    if not name.strip("."):
        name = f"_{name}"
    return name
