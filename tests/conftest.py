"""Shared pytest configuration: the ``kernel`` marker and ``--block-kernel``.

``kernel`` marks a test that needs the CAD kernel (build123d or OCP), either
in-process or through a ``cadx`` subprocess that builds a design. The fast
suite is ``pytest -m "not kernel"`` (ADR 0068).

``--block-kernel`` proves the marking. It makes build123d and OCP raise
``ImportError`` for the whole session, in this process and in every
subprocess it spawns, so an unmarked test that needs the kernel fails instead
of passing or skipping. The fast suite must pass with it.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

KERNEL_MODULES = ("build123d", "OCP")

# Substring of the shim's ImportError message. It survives into
# pytest.importorskip's skip reason, which is how a skip caused by the block
# is told apart from an ordinary optional-dependency skip.
BLOCK_TAG = "blocked by --block-kernel"

# ModuleNotFoundError, not plain ImportError: pytest.importorskip skips only on
# the former without a deprecation warning.
_SHIM_SOURCE = (
    f'raise ModuleNotFoundError("{{name}} is {BLOCK_TAG} (tests/conftest.py, ADR 0068)", name="{{name}}")\n'
)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--block-kernel",
        action="store_true",
        default=False,
        help="make build123d and OCP unimportable, including in subprocesses, "
        "to prove every kernel test is marked 'kernel' (ADR 0068)",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "kernel: needs the CAD kernel (build123d/OCP) in-process or in a cadx subprocess; "
        'the fast suite is -m "not kernel" (ADR 0068)',
    )
    if config.getoption("--block-kernel"):
        _install_block(config)


def _install_block(config: pytest.Config) -> None:
    already = [m for m in KERNEL_MODULES if m in sys.modules]
    if already:  # pragma: no cover - only if a plugin imported the kernel first
        raise pytest.UsageError(f"--block-kernel: {already} imported before conftest ran")

    shim = Path(tempfile.mkdtemp(prefix="cadx-kernel-block-"))
    for name in KERNEL_MODULES:
        package = shim / name
        package.mkdir()
        (package / "__init__.py").write_text(_SHIM_SOURCE.format(name=name), encoding="utf-8")
    shim_dir = str(shim)

    sys.path.insert(0, shim_dir)
    os.environ["PYTHONPATH"] = _prepend(shim_dir, os.environ.get("PYTHONPATH"))

    # Many test helpers pass env={..., "PYTHONPATH": "<repo>/src"}, replacing
    # the inherited path. Re-prepend the shim to any explicit env so those
    # subprocesses (and the cadx.worker they spawn, which inherits) stay blocked.
    original_init = subprocess.Popen.__init__

    def blocked_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        env = kwargs.get("env")
        if env is not None:
            env = dict(env)
            env["PYTHONPATH"] = _prepend(shim_dir, env.get("PYTHONPATH"))
            kwargs["env"] = env
        original_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = blocked_init  # type: ignore[method-assign]
    config.stash[_SHIM_KEY] = shim_dir


def pytest_unconfigure(config: pytest.Config) -> None:
    shim_dir = config.stash.get(_SHIM_KEY, None)
    if shim_dir is not None:
        shutil.rmtree(shim_dir, ignore_errors=True)


_SHIM_KEY = pytest.StashKey[str]()


def _prepend(entry: str, path: str | None) -> str:
    return entry if not path else entry + os.pathsep + path


def _blocked(config: pytest.Config) -> bool:
    return _SHIM_KEY in config.stash


def _declares_module_kernel_mark(path: Path) -> bool:
    """True if the file assigns a top-level ``pytestmark`` that names ``kernel``.

    Read from source because a module whose import failed has no attributes.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return False
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
                if node.value is not None and "kernel" in ast.unparse(node.value):
                    return True
    return False


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector: pytest.Collector):  # type: ignore[no-untyped-def]
    report = yield
    if not _blocked(collector.config) or not isinstance(collector, pytest.Module):
        return report
    if report.outcome == "passed" or BLOCK_TAG not in str(report.longrepr):
        return report
    path = Path(collector.path)
    if _declares_module_kernel_mark(path):
        # Whole-module kernel tests: their import needs the kernel, so they
        # cannot even be collected. That is expected, not a defect.
        report.outcome = "skipped"
        report.longrepr = (str(path), 0, "Skipped: kernel module, kernel blocked")
    else:
        report.outcome = "failed"
        report.longrepr = (
            f"{path}: import needs the CAD kernel but the module is not marked "
            "'kernel' (add pytestmark = pytest.mark.kernel; ADR 0068)\n"
            f"{report.longrepr}"
        )
    return report


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):  # type: ignore[no-untyped-def]
    report = yield
    if (
        _blocked(item.config)
        and report.skipped
        and BLOCK_TAG in str(report.longrepr)
        and item.get_closest_marker("kernel") is None
    ):
        report.outcome = "failed"
        report.longrepr = (
            f"{item.nodeid} skipped because the kernel is blocked, but it is not "
            "marked 'kernel' (ADR 0068)"
        )
    return report
