"""`cadx loop` robustness (ADR 0062).

Kernel-free: the designs publish plain dict geometry. Most tests call
``loop_until_done`` in process; the CLI tests cover option wiring.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import cadx.loop
from cadx.loop import loop_until_done


GOOD_DESIGN = """
from cadx import publish


def build(params):
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [params.get("width_mm", 12), 20, 4]}}, role="final")
"""

BROKEN_DESIGN = "def build(params)\n    return None\n"  # syntax error

REQUIREMENTS = """
checks:
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: 12
    tolerance: 0.1
"""

# Records what the agent saw, then installs a working design.
REPAIR_AGENT = """
import json, os
from pathlib import Path

seen = {key: value for key, value in os.environ.items() if key.startswith("CADX_")}
diagnostics = Path(seen["CADX_DIAGNOSTICS_PATH"])
seen["diagnostics_status"] = json.loads(diagnostics.read_text())["status"]
calls = json.loads(Path("seen.json").read_text()) if Path("seen.json").exists() else []
calls.append(seen)
Path("seen.json").write_text(json.dumps(calls))
Path("design.py").write_text(GOOD)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requirements.yaml").write_text(REQUIREMENTS, encoding="utf-8")
    return tmp_path


def _loop(project: Path, agent_command: str | None, max_iterations: int, **kwargs):
    return loop_until_done(
        project / "design.py",
        project / "params.yaml",
        project / "requirements.yaml",
        project / "runs",
        project / "loop.json",
        agent_command,
        max_iterations,
        30,
        **kwargs,
    )


def _record(project: Path) -> dict:
    return json.loads((project / "loop.json").read_text())


def test_failed_run_is_handed_to_the_agent_which_repairs_it(project):
    (project / "design.py").write_text(BROKEN_DESIGN, encoding="utf-8")
    agent = project / "agent.py"
    agent.write_text(f"GOOD = {GOOD_DESIGN!r}\n" + REPAIR_AGENT, encoding="utf-8")

    result = _loop(project, f"{sys.executable} {agent}", 3)

    assert result["status"] == "pass"
    assert result["iterations"] == 2
    record = _record(project)
    first = record["iterations"][0]
    assert first["run"]["status"] == "error"
    assert first["render"] is None
    assert first["agent_command"]["status"] == "ok"
    (seen,) = json.loads((project / "seen.json").read_text())
    assert seen["CADX_RUN_STATUS"] == "error"
    assert seen["CADX_EVALUATION_STATUS"] == "error"
    assert seen["CADX_REPORT_PATH"] == ""
    assert seen["diagnostics_status"] == "error"
    assert Path(seen["CADX_DIAGNOSTICS_PATH"]).parent == Path(first["run"]["artifact_dir"])


def test_runs_that_always_fail_reach_the_limit_as_run_failed(project):
    (project / "design.py").write_text(BROKEN_DESIGN, encoding="utf-8")

    result = _loop(project, None, 2)

    assert result["status"] == "error"
    assert result["reason"] == "run_failed"
    assert result["iterations"] == 2
    assert result["final_report_path"] == ""
    assert [it["run"]["status"] for it in _record(project)["iterations"]] == ["error", "error"]


def test_render_failure_is_a_warning_and_evaluation_still_decides(project, monkeypatch):
    (project / "design.py").write_text(GOOD_DESIGN, encoding="utf-8")

    def broken_render(run_dir):
        raise RuntimeError("projection failed")

    monkeypatch.setattr(cadx.loop, "render_run", broken_render)

    result = _loop(project, None, 1)

    assert result["status"] == "pass"
    iteration = _record(project)["iterations"][0]
    assert iteration["render"] is None
    assert iteration["warnings"] == [{"type": "render_failed", "message": "RuntimeError: projection failed"}]
    assert iteration["evaluation"]["status"] == "pass"


def test_successful_render_records_no_warning(project):
    (project / "design.py").write_text(GOOD_DESIGN, encoding="utf-8")

    _loop(project, None, 1)

    iteration = _record(project)["iterations"][0]
    assert iteration["render"] is not None
    assert "warnings" not in iteration


def _failing_eval_design(project: Path) -> None:
    (project / "design.py").write_text(GOOD_DESIGN, encoding="utf-8")
    (project / "params.yaml").write_text("width_mm: 80\n", encoding="utf-8")


def _pid_alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/status").read_text()
    except FileNotFoundError:
        return False
    return "\nState:\tZ" not in state


def test_hung_agent_is_killed_with_its_process_group(project):
    _failing_eval_design(project)
    command = "sleep 60 & echo $! > child.pid; wait"

    started = time.monotonic()
    result = _loop(project, command, 3, agent_timeout_seconds=1)
    elapsed = time.monotonic() - started

    assert elapsed < 20
    assert result["status"] == "error"
    assert result["reason"] == "agent_timeout"
    assert result["iterations"] == 1
    agent = _record(project)["iterations"][0]["agent_command"]
    assert agent["status"] == "agent_timeout"
    assert agent["returncode"] is None
    assert agent["timeout_seconds"] == 1
    child = int((project / "child.pid").read_text())
    deadline = time.monotonic() + 5
    while _pid_alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _pid_alive(child)


def test_zero_agent_timeout_disables_the_limit(project):
    _failing_eval_design(project)

    result = _loop(project, "sleep 1.5", 2, agent_timeout_seconds=0)

    assert result["reason"] == "max_iterations"
    assert _record(project)["iterations"][0]["agent_command"]["status"] == "ok"


def test_failing_agent_is_recorded_as_failed(project):
    _failing_eval_design(project)

    result = _loop(project, "exit 3", 2)

    assert result["reason"] == "agent_failed"
    agent = _record(project)["iterations"][0]["agent_command"]
    assert agent["status"] == "failed"
    assert agent["returncode"] == 3


def run_cadx(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    return subprocess.run(
        [sys.executable, "-m", "cadx.cli", *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


def test_cli_agent_timeout_option_stops_the_loop(project):
    _failing_eval_design(project)

    result = run_cadx(
        project, "loop", "design.py", "--agent-command", "sleep 60", "--agent-timeout-seconds", "1"
    )

    assert result.returncode == 1, result.stderr
    payload = json.loads(result.stdout)
    assert payload["reason"] == "agent_timeout"


def test_cli_rejects_a_negative_agent_timeout(project):
    result = run_cadx(project, "loop", "design.py", "--agent-timeout-seconds", "-1")

    assert result.returncode == 2
    assert "agent-timeout-seconds" in result.stderr
