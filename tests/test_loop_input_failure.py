"""`cadx loop` treats an input file broken in mid-loop as a failed iteration (ADR 0074).

Kernel-free: the designs publish plain dict geometry. The agent command is a
small Python script that breaks an input file on iteration 1 and restores it
on iteration 2, so the loop must reach iteration 3 to converge.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.files import ParamsFileError, RequirementsFileError
from cadx.loop import loop_until_done


DESIGN = """
from cadx import publish


def build(params):
    publish("plate", {"bbox": {"min": [0, 0, 0], "max": [params.get("width_mm", 12), 20, 4]}}, role="final")
"""

# Fails until iteration 3 (the width check wants 12; the params say 10 until
# the agent restores 12), so the loop cannot pass early.
REQUIREMENTS = """
checks:
  - id: width
    type: dimension
    target: obj.plate.bbox.size.x
    equals: 12
    tolerance: 0.1
"""

# Iteration 1: break TARGET (delete or corrupt). Iteration 2: write the good
# content. Records what the agent saw on every call.
AGENT = """
import json, os, sys
from pathlib import Path

target, mode, good = sys.argv[1], sys.argv[2], sys.argv[3]
seen = {key: value for key, value in os.environ.items() if key.startswith("CADX_")}
diag = seen.get("CADX_DIAGNOSTICS_PATH", "")
seen["diagnostics"] = json.loads(Path(diag).read_text()) if diag and Path(diag).exists() else None
calls = json.loads(Path("seen.json").read_text()) if Path("seen.json").exists() else []
calls.append(seen)
Path("seen.json").write_text(json.dumps(calls))
if seen["CADX_ITERATION"] == "1":
    if mode == "delete":
        Path(target).unlink()
    else:
        Path(target).write_text("width_mm: [1, 2\\n")
else:
    Path(target).write_text(Path(good).read_text())
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "design.py").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "params.yaml").write_text("width_mm: 10\n", encoding="utf-8")
    (tmp_path / "requirements.yaml").write_text(REQUIREMENTS, encoding="utf-8")
    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    return tmp_path


def _agent(project: Path, target: str, mode: str, good_text: str) -> str:
    (project / "good.txt").write_text(good_text, encoding="utf-8")
    return f"{sys.executable} agent.py {target} {mode} good.txt"


def _loop(project: Path, agent_command: str | None, max_iterations: int = 3) -> dict:
    return loop_until_done(
        Path("design.py"),
        Path("params.yaml"),
        Path("requirements.yaml"),
        Path("artifacts/runs"),
        Path("artifacts/loop.json"),
        agent_command,
        max_iterations,
        30,
        params_required=True,
    )


def _seen(project: Path) -> list[dict]:
    return json.loads((project / "seen.json").read_text())


# --- decision 2: a mid-loop input error goes to the agent ----------------------


@pytest.mark.parametrize("mode", ["delete", "corrupt"])
def test_agent_repairs_a_params_file_it_broke(project, mode):
    command = _agent(project, "params.yaml", mode, "width_mm: 12\n")

    payload = _loop(project, command)

    assert payload["status"] == "pass"
    assert payload["iterations"] == 3
    assert "message" not in payload
    second = _seen(project)[1]
    assert second["CADX_ITERATION"] == "2"
    assert second["CADX_RUN_STATUS"] == "error"
    assert second["CADX_EVALUATION_STATUS"] == "error"
    assert second["CADX_LAST_RUN_DIR"] == ""
    diagnostics = second["diagnostics"]
    assert diagnostics["status"] == "error"
    assert diagnostics["errors"][0]["type"] == "ParamsFileError"
    assert "params.yaml" in diagnostics["errors"][0]["message"]

    record = json.loads((project / "artifacts/loop.json").read_text())
    broken = record["iterations"][1]
    assert broken["run"]["status"] == "error"
    assert broken["run"]["artifact_dir"] is None
    assert broken["input_error"]["type"] == "ParamsFileError"
    assert "params.yaml" in broken["input_error"]["message"]
    assert record["status"] == "pass"
    # The failed iteration allocated no run directory: runs 0001 and 0002 exist.
    assert sorted(p.name for p in (project / "artifacts/runs").iterdir()) == ["0001", "0002"]


def test_agent_repairs_a_design_file_it_deleted(project):
    command = _agent(project, "design.py", "delete", DESIGN)
    (project / "params.yaml").write_text("width_mm: 12\n", encoding="utf-8")
    # Make iteration 1 fail its check so the agent runs: want 99 at first.
    (project / "requirements.yaml").write_text(REQUIREMENTS.replace("12", "99"), encoding="utf-8")

    # The agent restores the design on iteration 2; the requirements must
    # pass on iteration 3, so restore them in the same call.
    (project / "agent.py").write_text(
        AGENT.replace(
            "Path(target).write_text(Path(good).read_text())",
            "Path(target).write_text(Path(good).read_text())\n"
            "    Path('requirements.yaml').write_text(Path('requirements.yaml').read_text().replace('99', '12'))",
        ),
        encoding="utf-8",
    )

    payload = _loop(project, command)

    assert payload["status"] == "pass"
    assert payload["iterations"] == 3
    second = _seen(project)[1]
    assert second["CADX_RUN_STATUS"] == "error"
    assert second["diagnostics"]["errors"][0]["type"] == "DesignFileError"
    assert "design file not found: design.py" in second["diagnostics"]["errors"][0]["message"]


def test_agent_repairs_a_requirements_file_it_deleted(project):
    command = _agent(project, "requirements.yaml", "delete", REQUIREMENTS)
    # The agent also fixes the width on iteration 2 so iteration 3 passes.
    (project / "agent.py").write_text(
        AGENT.replace(
            "Path(target).write_text(Path(good).read_text())",
            "Path(target).write_text(Path(good).read_text())\n"
            "    Path('params.yaml').write_text('width_mm: 12\\n')",
        ),
        encoding="utf-8",
    )

    payload = _loop(project, command)

    assert payload["status"] == "pass"
    assert payload["iterations"] == 3
    second = _seen(project)[1]
    assert second["CADX_RUN_STATUS"] == "error"
    assert second["CADX_EVALUATION_STATUS"] == "error"
    # A requirements error follows a real run, whose directory the agent gets.
    assert second["CADX_LAST_RUN_DIR"].endswith("0002")
    error = second["diagnostics"]["errors"][0]
    assert error["type"] == "RequirementsFileError"  # ADR 0069 names it
    assert "requirements.yaml" in error["message"]

    record = json.loads((project / "artifacts/loop.json").read_text())
    broken = record["iterations"][1]
    assert broken["run"]["status"] == "ok"
    assert broken["evaluation"]["status"] == "error"
    assert broken["input_error"]["type"] == "RequirementsFileError"


def test_a_requirements_value_error_is_caught_by_base_class(project, monkeypatch):
    # Stands in for the named ValueError subclass another track gives
    # evaluate_run for a requirements file that does not parse.
    import cadx.loop

    real = cadx.loop.evaluate_run
    calls = {"n": 0}

    class RequirementsFileError(ValueError):
        pass

    def flaky(run_dir, requirements, timeout):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RequirementsFileError(f"requirements file {requirements} is not a mapping")
        return real(run_dir, requirements, timeout)

    monkeypatch.setattr(cadx.loop, "evaluate_run", flaky)
    command = _agent(project, "params.yaml", "corrupt", "width_mm: 12\n")
    # The agent's iteration-1 corruption would hide this case; keep params good.
    (project / "agent.py").write_text(AGENT.replace('if seen["CADX_ITERATION"] == "1":', "if False:"), encoding="utf-8")

    payload = _loop(project, command)

    assert payload["status"] == "pass"
    error = _seen(project)[1]["diagnostics"]["errors"][0]
    assert error["type"] == "RequirementsFileError"
    assert "not a mapping" in error["message"]


# --- decision 1: iteration 1 is unchanged -------------------------------------


def test_first_iteration_bad_params_still_raises_with_no_run_directory(project):
    (project / "params.yaml").write_text("- 1\n", encoding="utf-8")

    with pytest.raises(ParamsFileError, match="params.yaml"):
        _loop(project, "true")

    assert not (project / "artifacts" / "runs").exists()


def test_first_iteration_missing_requirements_still_raises(project):
    (project / "requirements.yaml").unlink()

    # ADR 0069: the named error, raised before the first run allocates a
    # directory (the loop checks the requirements file up front).
    with pytest.raises(RequirementsFileError, match="requirements.yaml"):
        _loop(project, "true")

    assert not (project / "artifacts" / "runs").exists()


# --- decisions 3 and 4: no agent, or the last iteration ------------------------


# Deletes the params file while it runs, so the next iteration's load fails
# with no agent command involved.
SELF_DELETING_DESIGN = DESIGN + """
    from pathlib import Path
    Path("params.yaml").unlink(missing_ok=True)
"""


def test_without_an_agent_the_loop_ends_run_failed_with_the_message(project):
    (project / "design.py").write_text(SELF_DELETING_DESIGN, encoding="utf-8")

    payload = _loop(project, None, max_iterations=3)

    assert payload["status"] == "error"
    assert payload["reason"] == "run_failed"
    assert payload["iterations"] == 3
    assert "params.yaml" in payload["message"]
    record = json.loads((project / "artifacts/loop.json").read_text())
    assert record["message"] == payload["message"]
    assert "agent_command" not in record["iterations"][1]


def test_a_break_on_the_last_iteration_ends_run_failed_without_calling_the_agent(project):
    command = _agent(project, "params.yaml", "delete", "width_mm: 12\n")

    payload = _loop(project, command, max_iterations=2)

    assert payload["status"] == "error"
    assert payload["reason"] == "run_failed"
    assert "params.yaml" in payload["message"]
    assert len(_seen(project)) == 1


def test_a_later_good_iteration_clears_the_message(project):
    # Break on iteration 1, repair on 2, but the check still fails (width 10):
    # the loop ends fail/max_iterations, not run_failed, and has no message.
    command = _agent(project, "params.yaml", "delete", "width_mm: 10\n")

    payload = _loop(project, command, max_iterations=3)

    assert payload["status"] == "fail"
    assert payload["reason"] == "max_iterations"
    assert "message" not in payload


def test_cli_loop_reports_a_mid_loop_break_as_json_without_a_traceback(project):
    command = _agent(project, "params.yaml", "delete", "width_mm: 12\n")
    repo_root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(repo_root / "src")}

    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "loop", "design.py", "--params", "params.yaml",
         "--agent-command", command, "--max-iterations", "2"],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    payload = json.loads(result.stdout)
    assert payload["reason"] == "run_failed"
    assert "params.yaml" in payload["message"]
