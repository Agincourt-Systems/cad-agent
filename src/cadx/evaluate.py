"""Requirement evaluation for inspected CAD runs.

The evaluator intentionally works from ``spatial.json`` instead of CAD objects.
This gives the coding agent deterministic observations even when it cannot
load or visually inspect the underlying geometry.

This module is the orchestration: the per-check failure boundary, dispatch,
the ``parametric`` aggregation, ``report.md``, :func:`evaluate_run`, and
:func:`sweep_run`. The check families and the requirements validator live in
their own modules (ADR 0076).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cadx.check_refs import SpatialFactsError
from cadx.dfm import evaluate_manufacturability
from cadx.feature_checks import check_feature_alignment, check_feature_count, check_feature_dimension
from cadx.files import RequirementsFileError, check_run_dir, find_non_finite, read_json, write_json
from cadx.mass_checks import check_center_of_mass, check_stability
from cadx.object_checks import (
    check_bend,
    check_clearance,
    check_exact_clearance,
    check_interference,
    check_scalar_target,
)
from cadx.parametric import (
    check_snapshot,
    joint_limit_violations,
    overlay_params,
    recorded_params,
    run_param_set,
    sweep_dir_name,
)
from cadx.requirements import KNOWN_CHECK_TYPES, load_checks, validate_check
from cadx.view_cone import check_view_cone

# The names other code imports from this module. ``load_checks`` and
# ``SpatialFactsError`` are defined elsewhere and stay importable here (ADR
# 0076). ``UnsupportedCheckType`` was removed by ADR 0078.
__all__ = ["SpatialFactsError", "evaluate_run", "load_checks", "sweep_run"]


def _check_parametric(run_dir: Path, check: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Run the design across parameter sets and aggregate ordinary sub-checks.

    Useful for tolerance/stack-up studies: each parameter set re-runs the design
    into ``<run_dir>/sweeps/<check id>/NNNN`` and the listed sub-checks are
    evaluated against that set's ``spatial.json``. The aggregate passes only when
    every set passes. The sweep directory is cleared each evaluation so re-running
    is idempotent, but only after the run's ``source_snapshot.py`` is found; its name is the check id made path-safe by
    :func:`sweep_dir_name`. Each set overlays the run's parameters (ADR 0058, 0070);
    the record's ``base_params`` is that base, or ``None`` with a ``warning``
    when the run directory has no parameter record.
    """

    import shutil

    # Read the required keys, and check the snapshot every set re-runs, before
    # touching the filesystem, so a check that cannot run fails without first
    # deleting an earlier sweep's artifacts or leaving an empty sweep behind.
    param_sets = check["params"]
    check_snapshot(run_dir)
    sweep_root = run_dir / "sweeps" / sweep_dir_name(check["id"])
    if sweep_root.exists():
        shutil.rmtree(sweep_root)
    sweep_root.mkdir(parents=True, exist_ok=True)

    # ADR 0039 (D-009): opt-in enforcement of declared joint limits. Off by
    # default so every existing sweep behaves byte-for-byte as before (an
    # out-of-range pose stays a warning and the geometry is still placed as
    # requested); when on, a swept pose outside its declared range fails its set.
    fail_on_range = bool(check.get("fail_on_range_violation", False))

    # ADR 0058: each set overlays the run's own parameters, so a parameter the
    # set does not name keeps the value the run was executed with.
    base_params = recorded_params(run_dir)

    sets: list[dict[str, Any]] = []
    for params in param_sets:
        set_run_dir, status, errors = run_param_set(
            run_dir, overlay_params(base_params or {}, params), sweep_root, timeout
        )
        if status != "ok":
            # Carry the worker's error type and message (traceback dropped to
            # keep checks.json compact; it stays in the set's diagnostics.json).
            set_errors = [{"type": err.get("type"), "message": err.get("message")} for err in errors]
            sets.append(
                {"params": params, "status": "fail", "run_status": status, "errors": set_errors, "checks": []}
            )
            continue
        spatial = read_json(set_run_dir / "spatial.json")
        sub_checks = [
            _evaluate_check(spatial, sub, set_run_dir, timeout, position)
            for position, sub in enumerate(check.get("checks", []))
        ]
        range_violations = joint_limit_violations(set_run_dir) if fail_on_range else []
        set_passed = all(result["status"] == "pass" for result in sub_checks) and not range_violations
        set_record: dict[str, Any] = {
            "params": params,
            "status": "pass" if set_passed else "fail",
            "checks": sub_checks,
        }
        if range_violations:
            set_record["range_violations"] = range_violations
        sets.append(set_record)

    passed = sum(1 for entry in sets if entry["status"] == "pass")
    result: dict[str, Any] = {
        "id": check["id"],
        "type": "parametric",
        "status": "pass" if sets and passed == len(sets) else "fail",
        "passed": passed,
        "total": len(sets),
        "base_params": base_params,
        "sets": sets,
    }
    if base_params is None:
        result["warning"] = (
            "run directory has no usable params.resolved.yaml; "
            "each set ran with its own parameters only"
        )
    return result


def _evaluate_check(
    spatial: dict[str, Any],
    check: Any,
    run_dir: Path,
    timeout: float = 30.0,
    position: int | None = None,
) -> dict[str, Any]:
    """Evaluate one requirement entry; a malformed entry fails alone.

    This is the single boundary that keeps the ADR 0021/0022 promise: whatever
    goes wrong inside one check (a missing key, a wrong shape, a feature
    without the property the check needs, a kernel error) becomes a
    ``status: "fail"`` record with an ``error`` for that check, and the
    remaining checks still evaluate. Individual evaluators add more specific
    messages where they can; this guard is what makes the promise hold for
    the cases nobody anticipated.

    ``position`` is the entry's index in the requirements file. It names an
    entry that has no ``id`` (``check[<position>]``) so the record can still
    be listed in ``failed``. An unknown ``type`` is an invalid entry too
    (ADR 0078).
    """

    fallback_id = f"check[{position}]" if position is not None else "check[?]"
    if not isinstance(check, dict):
        return {
            "id": fallback_id,
            "type": None,
            "status": "fail",
            "error": f"check must be a mapping, got {type(check).__name__}: {check!r}",
        }
    missing = [key for key in ("id", "type") if key not in check]
    if missing:
        return {
            "id": check.get("id", fallback_id),
            "type": check.get("type"),
            "status": "fail",
            "error": f"check is missing required key(s) {missing}",
        }
    try:
        invalid = validate_check(check)
        if invalid is not None:
            return {"id": check["id"], "type": check["type"], "status": "fail", "error": invalid}
        result = _dispatch_check(spatial, check, run_dir, timeout)
        # ADR 0084: finite inputs can still overflow (a distance between
        # coordinates near the float limit). The strict writer would refuse
        # the whole checks.json, so the record that holds the number fails
        # here instead and the value is left out.
        non_finite = find_non_finite(result)
        if non_finite is not None:
            return {
                "id": check["id"],
                "type": check["type"],
                "status": "fail",
                "error": f"check produced a non-finite number: {non_finite[0]} is {non_finite[1]!r}; "
                "JSON cannot record it",
            }
        return result
    except SpatialFactsError as exc:
        # The message already names spatial.json; the generic prefix would hide it.
        return {"id": check["id"], "type": check["type"], "status": "fail", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - deliberate per-check boundary
        detail = f"missing key {exc.args[0]!r}" if isinstance(exc, KeyError) and exc.args else str(exc)
        return {
            "id": check["id"],
            "type": check["type"],
            "status": "fail",
            "error": f"could not evaluate check ({type(exc).__name__}): {detail}",
        }


def _dispatch_check(
    spatial: dict[str, Any], check: dict[str, Any], run_dir: Path, timeout: float = 30.0
) -> dict[str, Any]:
    """Route a requirement entry to its evaluator."""

    check_type = check["type"]
    if check_type in ("dimension", "topology"):
        return check_scalar_target(spatial, check)
    if check_type == "clearance":
        if check.get("method") == "exact":
            return check_exact_clearance(run_dir, check)
        return check_clearance(spatial, check)
    if check_type == "feature_count":
        return check_feature_count(spatial, check)
    if check_type == "feature_dimension":
        return check_feature_dimension(spatial, check)
    if check_type == "feature_alignment":
        return check_feature_alignment(spatial, check)
    if check_type == "interference":
        return check_interference(spatial, check, run_dir)
    if check_type == "center_of_mass":
        return check_center_of_mass(spatial, check)
    if check_type == "stability":
        return check_stability(spatial, check)
    if check_type == "view_cone":
        return check_view_cone(spatial, check)
    if check_type == "bend":
        return check_bend(run_dir, check, spatial)
    if check_type == "manufacturability":
        return evaluate_manufacturability(spatial, check)
    if check_type == "parametric":
        return _check_parametric(run_dir, check, timeout)
    # validate_check admits only the types routed above (ADR 0078).
    raise AssertionError(f"no evaluator for check type {check_type!r}")  # pragma: no cover


def _run_relative(path: Path, run_dir: Path) -> str:
    """Return a stable path label for reports.

    The report is stored inside the run directory, so relative artifact paths
    are easier for agents and humans to scan than absolute temporary paths.
    """

    try:
        return path.relative_to(run_dir).as_posix()
    except ValueError:
        return str(path)


def _existing_artifacts(run_dir: Path) -> list[tuple[str, Path]]:
    """List relevant artifacts that already exist for this run.

    Rendering is a separate command. The evaluator records visual artifacts only
    when they exist so `evaluate` remains useful before and after `render`.
    """

    candidates = [
        ("diagnostics", run_dir / "diagnostics.json"),
        ("spatial", run_dir / "spatial.json"),
        ("checks", run_dir / "checks.json"),
        ("contact_sheet", run_dir / "views" / "contact.png"),
        ("render_manifest", run_dir / "views" / "render_manifest.json"),
    ]
    return [(label, path) for label, path in candidates if path.exists()]


def _write_report(run_dir: Path, payload: dict[str, Any]) -> Path:
    """Write the concise Markdown report agents use for convergence context."""

    status = payload["status"].upper()
    lines = [
        "# CAD Agent Run Report",
        "",
        f"Status: {status}",
        f"Checks: {payload['passed']}/{payload['total']} passed",
        "",
    ]

    failed_checks = [check for check in payload["checks"] if check["status"] != "pass"]
    if failed_checks:
        lines.extend(["## Failed Checks", ""])
        for check in failed_checks:
            lines.extend(
                [
                    f"- {check['id']} ({check['type']})",
                    f"  observed: {check.get('observed')}",
                    f"  expected: {check.get('expected')}",
                ]
            )
            if "tolerance" in check:
                lines.append(f"  tolerance: {check['tolerance']}")
            # The error is usually the whole explanation for a failed check
            # (unresolved target, malformed entry), so the agent must see it.
            if check.get("error"):
                lines.append(f"  error: {check['error']}")
        lines.append("")
    else:
        lines.extend(["## Failed Checks", "", "None.", ""])

    lines.extend(["## Artifacts", ""])
    for label, path in _existing_artifacts(run_dir):
        lines.append(f"- {label}: {_run_relative(path, run_dir)}")
    lines.append("")

    report_path = run_dir / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def sweep_run(run_dir: Path, requirements_path: Path, timeout: float = 30.0) -> dict[str, Any]:
    """Evaluate only the ``parametric`` checks in a requirements file.

    A focused, read-mostly view that runs each parametric sweep and reports the
    aggregate verdicts without rewriting ``checks.json`` (which ``evaluate``
    owns).

    Every entry that is not of a known non-parametric type is evaluated: an
    unknown type or a malformed entry might have been meant as a sweep, so it
    fails rather than being skipped (ADR 0078). Writes no result file;
    ``checks.json`` belongs to ``evaluate``.

    Raises :class:`RequirementsFileError` for a file :func:`load_checks`
    rejects, or one that leaves nothing to evaluate: a sweep that ran nothing
    must not pass (ADR 0069).
    """

    skipped = set(KNOWN_CHECK_TYPES) - {"parametric"}
    parametric = [
        (position, check)
        for position, check in enumerate(load_checks(requirements_path))
        if not (isinstance(check, dict) and isinstance(check.get("type"), str) and check["type"] in skipped)
    ]
    if not parametric:
        raise RequirementsFileError(
            f"requirements file {requirements_path} defines no parametric checks; cadx sweep has nothing to run"
        )
    # A parametric check reads each set's own spatial.json, never the base
    # run's, so no spatial facts are loaded here.
    sweeps = [_evaluate_check({}, check, run_dir, timeout, position) for position, check in parametric]
    failed = [sweep["id"] for sweep in sweeps if sweep["status"] != "pass"]
    return {"status": "pass" if not failed else "fail", "sweeps": sweeps, "failed": failed}


def evaluate_run(run_dir: Path, requirements_path: Path, timeout: float = 30.0) -> dict[str, Any]:
    """Evaluate ``requirements.yaml`` against a run's spatial facts.

    Writes ``checks.json`` and ``report.md`` in ``run_dir``. Any earlier pair
    is deleted first, so a call that raises leaves no result to be read as
    current (ADR 0078). Raises :class:`RunDirectoryError` when ``run_dir`` is
    not a directory or has no ``spatial.json``, and
    :class:`RequirementsFileError` when :func:`load_checks` rejects the file
    (ADR 0069); both are ``ValueError`` subclasses.
    """

    check_run_dir(run_dir)
    for name in ("checks.json", "report.md"):
        (run_dir / name).unlink(missing_ok=True)
    check_run_dir(run_dir, ("spatial.json",))
    spatial = read_json(run_dir / "spatial.json")
    checks = load_checks(requirements_path)
    results = [_evaluate_check(spatial, check, run_dir, timeout, position) for position, check in enumerate(checks)]
    failed = [result["id"] for result in results if result["status"] != "pass"]

    payload = {
        "schema_version": "1.0",
        "status": "pass" if not failed else "fail",
        "passed": len(results) - len(failed),
        "total": len(results),
        "failed": failed,
        "checks": results,
    }
    write_json(run_dir / "checks.json", payload)
    report_path = _write_report(run_dir, payload)
    return {
        "status": payload["status"],
        "passed": payload["passed"],
        "total": payload["total"],
        "failed": failed,
        "checks_path": str(run_dir / "checks.json"),
        "report_path": str(report_path),
    }
