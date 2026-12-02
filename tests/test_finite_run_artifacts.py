"""A design run writes strict JSON or fails naming the non-finite value (ADR 0084).

A design that publishes NaN or an infinity used to succeed and write it into
``diagnostics.json`` and ``spatial.json``. The strict writer now raises inside
the worker, so the run fails with the value's JSON path in ``errors``.
Degenerate but valid designs (a zero-volume face with a material, an empty
part) keep running and write strict JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.cli import main

pytestmark = pytest.mark.kernel


def _reject_constant(name: str) -> None:
    raise AssertionError(f"non-finite JSON constant {name}")


def _run(tmp_path: Path, body: str, capsys) -> tuple[int, dict]:
    design = tmp_path / "design.py"
    design.write_text(
        "from build123d import *\nfrom cadx import publish, publish_feature\n\n\ndef build(params):\n" + body,
        encoding="utf-8",
    )
    code = main(["run", str(design), "--artifact-root", str(tmp_path / "runs")])
    payload = json.loads(capsys.readouterr().out, parse_constant=_reject_constant)
    for path in tmp_path.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    return code, payload


@pytest.mark.parametrize(
    ("body", "location"),
    [
        (
            "    publish('b', Box(10, 10, 10))\n"
            "    publish_feature('h', kind='cylindrical_hole', diameter=float('nan'))\n",
            "features[0].diameter is nan",
        ),
        ("    publish('b', Box(10, 10, 10), density=float('inf'))\n", "published[0].mass_properties.mass is inf"),
    ],
    ids=["nan-feature", "infinite-density"],
)
def test_design_that_publishes_a_non_finite_number_fails_naming_it(tmp_path, capsys, body, location):
    code, payload = _run(tmp_path, body, capsys)

    assert code == 1
    assert payload["status"] == "error"
    message = payload["errors"][0]["message"]
    assert "diagnostics.json" in message
    assert location in message


@pytest.mark.parametrize(
    "body",
    [
        "    publish('b', Box(10, 10, 10), material='aluminum')\n    publish('f', Rectangle(5, 5), material='steel')\n",
        "    publish('p', Part())\n",
    ],
    ids=["zero-volume-face", "empty-part"],
)
def test_degenerate_valid_design_still_runs(tmp_path, capsys, body):
    code, payload = _run(tmp_path, body, capsys)

    assert code == 0
    assert payload["status"] == "ok"
