"""Command line interface for the CAD agent harness.

The CLI is the stable contract for coding agents. Each subcommand prints a
single JSON object so callers do not need to scrape human-oriented logs.
Detailed records are written to the run directory for later inspection.
"""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path
from typing import Any

from cadx.bom import build_bom
from cadx.compare import compare_runs
from cadx.evaluate import evaluate_run, sweep_run
from cadx.files import (
    ArtifactFileError,
    ParamsFileError,
    RequirementsFileError,
    RunDirectoryError,
    check_run_dir,
    init_project,
    strict_dumps,
)
from cadx.inspector import inspect_run
from cadx.loop import DEFAULT_AGENT_TIMEOUT_SECONDS, loop_until_done
from cadx.renderer import render_run, render_shots
from cadx.runner import DesignFileError, run_design
from cadx.shared import SpatialFactsError


def _print(payload: dict[str, Any]) -> None:
    """Emit compact, strict JSON for machine consumers.

    Raises ``ValueError`` naming the value's JSON path, and prints nothing,
    when ``payload`` holds NaN or an infinity (ADR 0084).
    """

    print(strict_dumps(payload, "print the result", sort_keys=True))


# ADR 0061: an explicit --params must exist; the omitted default may be absent.
_DEFAULT_PARAMS = Path("params.yaml")
_PARAMS_HELP = "YAML mapping of design parameters (default: params.yaml if it exists)"


def _params_arg(args: argparse.Namespace) -> tuple[Path, bool]:
    """Return the params path and whether the user named it explicitly."""

    if args.params is None:
        return _DEFAULT_PARAMS, False
    return args.params, True


def _non_negative_seconds(text: str) -> float:
    """Parse a duration option; argparse turns the error into exit 2."""

    value = float(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {text}")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser with one subcommand per harness action."""

    parser = argparse.ArgumentParser(prog="cadx")
    subcommands = parser.add_subparsers(dest="command", required=True)

    subcommands.add_parser("init", help="Create starter design and requirement files")

    run_parser = subcommands.add_parser("run", help="Execute a build123d design")
    run_parser.add_argument("source", type=Path)
    run_parser.add_argument("--params", type=Path, default=None, help=_PARAMS_HELP)
    run_parser.add_argument("--artifact-root", type=Path, default=Path("artifacts/runs"))
    run_parser.add_argument("--timeout-seconds", type=float, default=30)

    inspect_parser = subcommands.add_parser("inspect", help="Write spatial.json for a run")
    inspect_parser.add_argument("run_dir", type=Path)

    render_parser = subcommands.add_parser("render", help="Write visual contact sheet artifacts")
    render_parser.add_argument("run_dir", type=Path)

    shots_parser = subcommands.add_parser(
        "shots", help="Render shaded PNG screenshots from several named cameras"
    )
    shots_parser.add_argument("run_dir", type=Path)
    shots_parser.add_argument(
        "--views",
        type=str,
        default=None,
        help="comma-separated camera names (default: iso,side,top). "
        "Valid: iso,top,side,front,rear",
    )
    shots_parser.add_argument("--out", type=Path, default=None, help="output directory")
    shots_parser.add_argument(
        "--light",
        type=str,
        default=None,
        help="light direction: 'camera' (front-light each view) or 'X,Y,Z' "
        "(default: the fixed legacy light)",
    )

    evaluate_parser = subcommands.add_parser("evaluate", help="Evaluate a run against requirements")
    evaluate_parser.add_argument("run_dir", type=Path)
    evaluate_parser.add_argument("--requirements", type=Path, default=Path("requirements.yaml"))
    evaluate_parser.add_argument("--timeout-seconds", type=float, default=30)

    sweep_parser = subcommands.add_parser("sweep", help="Run parametric requirement sweeps")
    sweep_parser.add_argument("run_dir", type=Path)
    sweep_parser.add_argument("--requirements", type=Path, default=Path("requirements.yaml"))
    sweep_parser.add_argument("--timeout-seconds", type=float, default=30)

    compare_parser = subcommands.add_parser("compare", help="Compare two inspected run directories")
    compare_parser.add_argument("left_run_dir", type=Path)
    compare_parser.add_argument("right_run_dir", type=Path)

    bom_parser = subcommands.add_parser("bom", help="Aggregate part metadata into bom.csv/bom.json")
    bom_parser.add_argument("run_dir", type=Path)

    publish_parser = subcommands.add_parser(
        "publish", help="Publish a run directory to apexmesh (ADR 0029)"
    )
    publish_parser.add_argument("run_dir", type=Path)
    publish_parser.add_argument("--project", help="apexmesh project name")
    publish_parser.add_argument("--project-id", help="apexmesh project id")
    publish_parser.add_argument(
        "--external-ref", help="override the run identity (default: <project-dir>:<run-number>)"
    )
    publish_parser.add_argument(
        "--force", action="store_true", help="publish even if this run already succeeded on the hub"
    )

    loop_parser = subcommands.add_parser("loop", help="Run/render/evaluate until pass or iteration limit")
    loop_parser.add_argument("source", type=Path)
    loop_parser.add_argument("--params", type=Path, default=None, help=_PARAMS_HELP)
    loop_parser.add_argument("--requirements", type=Path, default=Path("requirements.yaml"))
    loop_parser.add_argument("--artifact-root", type=Path, default=Path("artifacts/runs"))
    loop_parser.add_argument("--loop-path", type=Path, default=Path("artifacts/loop.json"))
    loop_parser.add_argument("--agent-command")
    loop_parser.add_argument("--max-iterations", type=int, default=3)
    loop_parser.add_argument("--timeout-seconds", type=float, default=30)
    loop_parser.add_argument(
        "--agent-timeout-seconds",
        type=_non_negative_seconds,
        default=DEFAULT_AGENT_TIMEOUT_SECONDS,
        help="kill the agent command's process group after this many seconds; 0 disables (ADR 0062)",
    )

    return parser


def _run_dir_artifacts(command: str, run_dir: Path) -> tuple[str, ...]:
    """Return the files ``command`` reads from ``run_dir`` without checking first.

    The readers in ``inspector``, ``renderer``, and ``bom`` open these files
    directly, so a missing one would escape as ``FileNotFoundError``. The
    other commands report their own missing artifact: ``evaluate`` (in
    ``evaluate_run``), ``compare`` (exit 2, ADR 0065), ``publish``
    (``build_plan``), and ``sweep`` (each parametric check fails alone).
    """

    if command == "inspect":
        return ("diagnostics.json",)
    if command == "render":
        # render inspects the run first when spatial.json is absent.
        return () if (run_dir / "spatial.json").is_file() else ("diagnostics.json",)
    if command == "shots":
        # Without diagnostics.json render_shots finds no export and would
        # report "ok" with no shots.
        return ("diagnostics.json",)
    if command == "bom":
        return ("diagnostics.json", "spatial.json")
    return ()


def _check_run_dirs(args: argparse.Namespace) -> None:
    """Raise :class:`RunDirectoryError` for a run directory the command cannot read.

    Runs before any option value is judged, so a missing run directory is
    the error reported even when an option is also invalid.
    """

    if args.command == "compare":
        run_dirs = [args.left_run_dir, args.right_run_dir]
    elif hasattr(args, "run_dir"):
        run_dirs = [args.run_dir]
    else:
        return
    for run_dir in run_dirs:
        check_run_dir(run_dir, _run_dir_artifacts(args.command, run_dir))


def _dispatch(args: argparse.Namespace) -> int:
    """Run one parsed subcommand and return its process exit code.

    Exit codes (ADR 0061, README "Exit codes"): 0 success or all checks
    passed; 1 a failed result or an error; 2 the command could not start
    (usage error, invalid option value, missing optional dependency).

    Split out from ``main`` so the top-level exception handler there can wrap
    the whole dispatch in a single try/except (deficiency D-010). Each branch
    is unchanged: subcommands that already emit their own ``{"status": ...}``
    JSON and choose their own exit code keep doing so; the wrapper only catches
    what would otherwise escape as a raw traceback.
    """

    _check_run_dirs(args)
    if args.command == "init":
        _print(init_project(Path.cwd()))
        return 0
    if args.command == "run":
        params, params_required = _params_arg(args)
        payload = run_design(
            args.source, params, args.artifact_root, args.timeout_seconds, params_required=params_required
        )
        _print(payload)
        return 0 if payload["status"] == "ok" else 1
    if args.command == "inspect":
        _print(inspect_run(args.run_dir))
        return 0
    if args.command == "render":
        payload = render_run(args.run_dir)
        _print(payload)
        return 0 if payload["status"] == "ok" else 1
    if args.command == "shots":
        views = [name.strip() for name in args.views.split(",") if name.strip()] if args.views else None
        try:
            payload = render_shots(args.run_dir, views=views, out_dir=args.out, light=args.light)
        except ArtifactFileError:
            # A corrupt diagnostics.json is a run-directory error (exit 1),
            # like a missing one, not an invalid option value.
            raise
        except ValueError as exc:
            _print({"status": "error", "message": str(exc)})
            return 2
        _print(payload)
        return 0 if payload["status"] == "ok" else 1
    if args.command in ("evaluate", "sweep"):
        evaluator = evaluate_run if args.command == "evaluate" else sweep_run
        payload = evaluator(args.run_dir, args.requirements, args.timeout_seconds)
        _print(payload)
        return 0 if payload["status"] == "pass" else 1
    if args.command == "compare":
        try:
            payload = compare_runs(args.left_run_dir, args.right_run_dir)
        except ValueError as exc:
            _print({"status": "error", "message": str(exc)})
            return 2
        _print(payload)
        return 0
    if args.command == "bom":
        _print(build_bom(args.run_dir))
        return 0
    if args.command == "publish":
        # apexmesh-client is optional; only this subcommand needs it.
        try:
            from apexmesh_client import ApexMeshClient, ApiError
        except ImportError:
            _print({
                "status": "error",
                "message": "apexmesh-client is not installed "
                "(pip install -e ../apexmesh/clients/python)",
            })
            return 2
        from cadx.apexmesh import AlreadyPublishedError, build_plan, execute_plan

        if (args.project is None) == (args.project_id is None):
            _print({"status": "error", "message": "provide exactly one of --project / --project-id"})
            return 2
        try:
            client = ApexMeshClient()
            project_id = args.project_id or client.find_project(args.project)["id"]
            plan = build_plan(args.run_dir, external_ref=args.external_ref)
            result = execute_plan(client, project_id, plan, force=args.force)
        except (AlreadyPublishedError, ApiError, KeyError, FileNotFoundError, ValueError) as exc:
            _print({"status": "error", "message": str(exc)})
            return 1
        _print({"status": "ok", **result})
        return 0
    if args.command == "loop":
        params, params_required = _params_arg(args)
        payload = loop_until_done(
            args.source,
            params,
            args.requirements,
            args.artifact_root,
            args.loop_path,
            args.agent_command,
            args.max_iterations,
            args.timeout_seconds,
            params_required=params_required,
            agent_timeout_seconds=args.agent_timeout_seconds,
        )
        _print(payload)
        return 0 if payload["status"] == "pass" else 1

    raise AssertionError(f"unhandled command {args.command!r}")


def main(argv: list[str] | None = None) -> int:
    """Dispatch the requested command and return a process exit code.

    The CLI's contract is one JSON object on stdout per subcommand so machine
    callers never scrape human-oriented logs (deficiency D-010). The named
    input errors (a params, design, or requirements file, a run directory, a
    JSON artifact that is not a JSON object, or a malformed list in
    ``spatial.json``) become a JSON error with exit 1 and no traceback;
    ``compare`` reports its own input errors with exit 2. Any other exception that
    escapes a subcommand is a defect: it is also turned into a JSON error
    object on stdout, matching the ``{"status": "error", "message": ...}``
    shape the ``shots`` and ``publish`` branches already use, but its
    traceback is written to stderr so interactive debugging keeps the stack.

    ``parse_args`` runs *outside* the try/except on purpose: argparse reports
    usage errors (unknown command, missing argument) by exiting 2 with its own
    message, a separate and already-structured contract we must not swallow.
    """

    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except (
        ParamsFileError,
        DesignFileError,
        RequirementsFileError,
        RunDirectoryError,
        ArtifactFileError,
        SpatialFactsError,
    ) as exc:
        # An input error, not a bug: the message names the file, so no traceback.
        _print({"status": "error", "message": str(exc)})
        return 1
    except Exception as exc:  # noqa: BLE001 - deliberate top-level JSON contract
        # Preserve the stack for humans; machine callers read stdout only.
        traceback.print_exc(file=sys.stderr)
        _print({"status": "error", "message": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
