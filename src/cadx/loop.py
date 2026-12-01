"""Bounded run/render/evaluate orchestration.

This module intentionally composes the public command implementations instead
of duplicating CAD logic. It is a thin control loop around existing artifacts,
which keeps it useful for any external coding agent command.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import Any

from cadx.evaluate import evaluate_run
from cadx.files import write_json
from cadx.renderer import render_run
from cadx.runner import run_design


DEFAULT_AGENT_TIMEOUT_SECONDS = 1800.0


def _run_agent_command(
    agent_command: str,
    iteration: int,
    run_dir: Path,
    run_status: str,
    evaluation: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    """Invoke the trusted external agent command after a failed iteration.

    The agent learns about the iteration from ``CADX_*`` environment
    variables. ``CADX_DIAGNOSTICS_PATH`` holds the run's error when the run
    itself failed (ADR 0062). ``timeout_seconds`` of 0 means no limit. Returns
    the command record; its ``status`` is ``ok``, ``failed`` (non-zero exit),
    or ``agent_timeout`` (``returncode`` is then None).
    """

    env = {
        **os.environ,
        "CADX_ITERATION": str(iteration),
        "CADX_LAST_RUN_DIR": str(run_dir),
        "CADX_RUN_STATUS": run_status,
        "CADX_DIAGNOSTICS_PATH": str(run_dir / "diagnostics.json"),
        "CADX_EVALUATION_STATUS": evaluation["status"],
        "CADX_REPORT_PATH": evaluation.get("report_path", ""),
        "CADX_CHECKS_PATH": evaluation.get("checks_path", ""),
    }
    # A new session makes the shell and everything it starts one process
    # group, so a timeout can kill the real agent, not only the shell.
    process = subprocess.Popen(
        agent_command,
        shell=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=Path.cwd(),
        env=env,
        start_new_session=True,
    )
    record: dict[str, Any] = {"command": agent_command}
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds or None)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:  # pragma: no cover - group exited during the race
            pass
        stdout, stderr = process.communicate()
        record.update(status="agent_timeout", returncode=None, timeout_seconds=timeout_seconds)
    else:
        record.update(status="ok" if process.returncode == 0 else "failed", returncode=process.returncode)
    record.update(stdout=stdout, stderr=stderr)
    return record


def _write_loop_record(loop_path: Path, record: dict[str, Any]) -> None:
    """Persist loop state after every iteration for debuggability."""

    write_json(loop_path, record)


def _finish(
    record: dict[str, Any], loop_path: Path, status: str, reason: str, final_report_path: str
) -> dict[str, Any]:
    """Write the final loop record and return the CLI payload."""

    record["status"] = status
    record["reason"] = reason
    _write_loop_record(loop_path, record)
    return {
        "status": status,
        "reason": reason,
        "iterations": len(record["iterations"]),
        "loop_path": str(loop_path),
        "final_report_path": final_report_path,
    }


def loop_until_done(
    source: Path,
    params: Path,
    requirements: Path,
    artifact_root: Path,
    loop_path: Path,
    agent_command: str | None,
    max_iterations: int,
    timeout_seconds: float,
    params_required: bool = False,
    agent_timeout_seconds: float = DEFAULT_AGENT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run the CAD loop until checks pass or no more iterations remain.

    ``params_required`` is True when the user named ``params`` explicitly; a
    missing or malformed params file then raises
    :class:`cadx.files.ParamsFileError` from the first run (ADR 0061).
    ``agent_timeout_seconds`` bounds each agent call (0: no limit).

    Returns ``status`` ``pass`` only after a passing evaluation. Otherwise:
    ``fail``/``max_iterations``, the last run's status/``run_failed`` when the
    limit is reached on a failed run, ``error``/``agent_failed``, or
    ``error``/``agent_timeout`` (ADR 0062).
    """

    iterations: list[dict[str, Any]] = []
    record: dict[str, Any] = {
        "schema_version": "1.0",
        "status": "running",
        "source": str(source),
        "params": str(params),
        "requirements": str(requirements),
        "max_iterations": max_iterations,
        "iterations": iterations,
    }

    final_report_path = ""
    run_status = "ok"
    for iteration in range(1, max_iterations + 1):
        run_payload = run_design(
            source, params, artifact_root, timeout_seconds, params_required=params_required
        )
        run_dir = Path(run_payload["artifact_dir"])
        run_status = run_payload["status"]
        iteration_record: dict[str, Any] = {
            "iteration": iteration,
            "run": run_payload,
        }
        iterations.append(iteration_record)

        if run_status != "ok":
            # ADR 0062: a failed run goes to the agent like a failed check.
            final_report_path = ""
            iteration_record["render"] = None
            evaluation = {"status": run_status, "failed": [], "report_path": ""}
            iteration_record["evaluation"] = evaluation
        else:
            # Evaluation does not need images, so a render error is a warning.
            try:
                iteration_record["render"] = render_run(run_dir)
            except Exception as exc:  # noqa: BLE001 - any renderer failure (ADR 0062)
                iteration_record["render"] = None
                iteration_record["warnings"] = [
                    {"type": "render_failed", "message": f"{type(exc).__name__}: {exc}"}
                ]
            # The evaluate leg shares the caller's timeout budget: a parametric
            # check re-runs the design, so it must not revert to the default.
            evaluation = evaluate_run(run_dir, requirements, timeout_seconds)
            final_report_path = evaluation["report_path"]
            iteration_record["evaluation"] = evaluation
            if evaluation["status"] == "pass":
                return _finish(record, loop_path, "pass", "checks_passed", final_report_path)

        if iteration < max_iterations and agent_command:
            agent_result = _run_agent_command(
                agent_command, iteration, run_dir, run_status, evaluation, agent_timeout_seconds
            )
            iteration_record["agent_command"] = agent_result
            if agent_result["status"] == "agent_timeout":
                return _finish(record, loop_path, "error", "agent_timeout", final_report_path)
            if agent_result["status"] == "failed":
                return _finish(record, loop_path, "error", "agent_failed", final_report_path)
        _write_loop_record(loop_path, record)

    if run_status != "ok":
        return _finish(record, loop_path, run_status, "run_failed", "")
    return _finish(record, loop_path, "fail", "max_iterations", final_report_path)
