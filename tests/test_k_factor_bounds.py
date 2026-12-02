"""ADR 0082: the k-factor lies between the faces of the sheet.

``k_factor`` outside ``[0, 1]`` is a unit or sign mistake and raises before
any geometry is built, so those tests need no kernel. A value above 0.5 is
accepted with a ``k_factor_unusual`` warning (most often a DIN 6935
correction factor, which is twice this k-factor); those tests build a part.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.sheetmetal import bend, bend_chain

REPO_ROOT = Path(__file__).resolve().parents[1]


def _bend_spec(k_factor):
    return {"angle_deg": 90.0, "inside_radius": 3.0, "k_factor": k_factor}


@pytest.mark.parametrize("k_factor", [44.0, 1.32, 1.0001, -0.01, -0.5])
def test_a_k_factor_outside_zero_to_one_is_an_error_naming_the_bend(k_factor):
    good = _bend_spec(0.44)
    with pytest.raises(ValueError) as info:
        bend_chain([30.0, 40.0, 30.0], [good, _bend_spec(k_factor)], thickness=3.0, width=20.0)
    message = str(info.value)
    assert message.startswith(f"bend 1: k_factor {k_factor:g} is outside 0 <= k_factor <= 1")
    # The definition, so the author can tell which quantity was meant.
    assert "fraction of the thickness measured from the inside face" in message


def test_a_percentage_gets_the_percentage_conversion():
    with pytest.raises(ValueError) as info:
        bend(40, 25, angle_deg=90, inside_radius=3, k_factor=44, thickness=3, width=20)
    assert "as a percentage, use k_factor=0.44" in str(info.value)


def test_an_offset_in_mm_gets_the_thickness_conversion():
    with pytest.raises(ValueError) as info:
        bend(40, 25, angle_deg=90, inside_radius=3, k_factor=1.32, thickness=3, width=20)
    assert "as the neutral-axis offset in mm, use k_factor=0.44" in str(info.value)


def test_a_negative_k_factor_says_the_axis_is_outside_the_material():
    with pytest.raises(ValueError) as info:
        bend(40, 25, angle_deg=90, inside_radius=3, k_factor=-0.5, thickness=3, width=20)
    message = str(info.value)
    assert "outside the material on the inside" in message
    assert "percentage" not in message


@pytest.mark.kernel
@pytest.mark.parametrize("k_factor", [0.0, 0.25, 0.44, 0.5])
def test_a_usual_k_factor_builds_with_no_warning(k_factor):
    part = bend(40, 25, angle_deg=90, inside_radius=3, k_factor=k_factor, thickness=3, width=20)
    assert part.folded.is_valid
    assert part.warnings == []


@pytest.mark.kernel
def test_a_k_factor_above_one_half_builds_with_one_warning_per_bend():
    specs = [_bend_spec(0.8), _bend_spec(0.44), _bend_spec(1.0)]
    part = bend_chain([30.0, 40.0, 40.0, 30.0], specs, thickness=3.0, width=20.0)

    assert part.folded.is_valid
    assert [(w["type"], w["bend"], w["k_factor"]) for w in part.warnings] == [
        ("k_factor_unusual", 0, 0.8),
        ("k_factor_unusual", 2, 1.0),
    ]
    message = part.warnings[0]["message"]
    assert message.startswith("bend 0: k_factor 0.8 is above 0.5")
    assert "DIN 6935" in message and "0.4" in message


@pytest.mark.kernel
def test_the_warning_reaches_diagnostics_with_the_part_label(tmp_path):
    (tmp_path / "design.py").write_text(
        "from cadx import publish_sheet_metal\nfrom cadx.sheetmetal import bend\n\n\n"
        "def build(params):\n"
        '    publish_sheet_metal("bracket", bend(40, 25, angle_deg=90, inside_radius=3, '
        "k_factor=0.8, thickness=3, width=20))\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", str(tmp_path / "design.py")],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    run_dir = tmp_path / json.loads(result.stdout)["artifact_dir"]
    diagnostics = json.loads((run_dir / "diagnostics.json").read_text(encoding="utf-8"))
    (warning,) = [w for w in diagnostics["warnings"] if w["type"] == "k_factor_unusual"]
    assert warning["label"] == "bracket"
    assert warning["bend"] == 0
    assert warning["k_factor"] == 0.8


def _sheet_entry(profile):
    warning = {"type": "k_factor_unusual", "bend": 0, "k_factor": 0.8, "message": "bend 0: ..."}
    return {"label": "bracket", "flat": {"profile": profile, "layer": "cut", "bend_lines": [], "warnings": [warning]}}


def test_the_warning_survives_a_missing_dxf_exporter(tmp_path, monkeypatch):
    from cadx.exports import export_sheet_metal

    monkeypatch.setitem(sys.modules, "build123d", None)  # import raises ImportError
    exports, warnings = export_sheet_metal(_sheet_entry(None), tmp_path)

    assert exports == []
    assert [(w["type"], w.get("label")) for w in warnings] == [
        ("k_factor_unusual", "bracket"),
        ("export_dependency_missing", None),
    ]


@pytest.mark.kernel
def test_the_warning_survives_a_failed_dxf_export(tmp_path):
    from cadx.exports import export_sheet_metal

    exports, warnings = export_sheet_metal(_sheet_entry(object()), tmp_path)

    assert exports == []
    assert [(w["type"], w["label"]) for w in warnings] == [
        ("k_factor_unusual", "bracket"),
        ("flat_export_failed", "bracket"),
    ]
