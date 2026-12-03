"""ADR 0087: a placement moves a dict publication's center of mass.

Before ADR 0087 a placed dict publication had its bounding box translated
and its ``mass_properties.center_of_mass`` copied as written, so the point
sat outside the placed box and the assembly center of mass weighted it there.
No test here needs the kernel.
"""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.normalize import normalize_published

REPO_ROOT = Path(__file__).resolve().parents[1]
INERTIA = [[1, 0, 0], [0, 2, 0], [0, 0, 3]]


def _arm(**mass):
    properties = {"volume": 1600.0, "center_of_mass": [20, 5, 2], "matrix_of_inertia": INERTIA, **mass}
    return {"bbox": {"min": [0, 0, 0], "max": [40, 10, 4]}, "mass_properties": properties, "topology": {"solids": 1}}


def _record(obj, placement=None):
    entry = {"label": "arm", "object": obj}
    if placement is not None:
        entry["placement"] = placement
    return normalize_published(entry)


@pytest.mark.parametrize(
    "placement",
    [[100, 0, -3], (100, 0, -3), {"position": [100, 0, -3]}, {"position": [100, 0, -3], "orientation": [0, 0, 0]}],
    ids=["list", "tuple", "mapping", "mapping-zero-orientation"],
)
def test_the_center_of_mass_moves_with_the_bounding_box(placement):
    record = _record(_arm(), placement)

    assert record["bbox"]["min"] == [100.0, 0.0, -3.0]
    assert record["mass_properties"]["center_of_mass"] == [120.0, 5.0, -1.0]
    assert all(isinstance(value, float) for value in record["mass_properties"]["center_of_mass"])


def test_the_other_mass_properties_are_copied_and_the_authored_dict_is_untouched():
    obj = _arm(area=1200.0)
    before = copy.deepcopy(obj)

    record = _record(obj, [100, 0, 0])

    assert obj == before
    assert record["mass_properties"] == {
        "volume": 1600.0,
        "area": 1200.0,
        "center_of_mass": [120.0, 5.0, 2.0],
        "matrix_of_inertia": INERTIA,
    }
    assert record["topology"] == {"solids": 1}


def test_a_dict_with_no_placement_is_recorded_as_written():
    record = _record(_arm())

    assert record["mass_properties"] == {"volume": 1600.0, "center_of_mass": [20, 5, 2], "matrix_of_inertia": INERTIA}
    assert [type(value) for value in record["mass_properties"]["center_of_mass"]] == [int, int, int]


@pytest.mark.parametrize(
    "obj",
    [
        {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}},
        {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}, "mass_properties": {"volume": 1.0}},
        {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}, "mass_properties": {"volume": 1.0, "center_of_mass": None}},
        {"bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}, "mass_properties": "unknown"},
        {"mass_properties": {"volume": 1.0}},
    ],
    ids=["no-mass-properties", "no-center", "null-center", "not-a-mapping", "no-bbox"],
)
def test_a_placed_dict_with_no_center_of_mass_keeps_its_other_keys(obj):
    record = _record(copy.deepcopy(obj), [5, 0, 0])

    assert record.get("mass_properties") == obj.get("mass_properties")


def test_a_center_of_mass_without_a_bbox_still_moves():
    record = _record({"mass_properties": {"volume": 1.0, "center_of_mass": [1.0, 2.0, 3.0]}}, [5, 0, 0])

    assert record["mass_properties"]["center_of_mass"] == [6.0, 2.0, 3.0]


@pytest.mark.parametrize(
    "center",
    [[20, 5], [20, 5, 2, 0], [20, "5", 2], [20, True, 2], [20, float("nan"), 2], [20, float("inf"), 2], "origin", 7],
    ids=["two", "four", "string-component", "bool-component", "nan", "inf", "string", "number"],
)
def test_a_malformed_center_of_mass_on_a_placed_dict_names_the_part_and_field(center):
    with pytest.raises(ValueError) as info:
        _record(_arm(center_of_mass=center), [100, 0, 0])

    assert str(info.value).startswith("object 'arm' mass_properties.center_of_mass")


# ------------------------------------------------------------------ cadx run


_DESIGN = """\
from cadx import mate, publish


def build(params):
    mass = {"volume": 1000.0, "center_of_mass": [5, 5, 5]}
    box = {"min": [0, 0, 0], "max": [10, 10, 10]}
    publish("base", {"bbox": box, "mass_properties": mass}, placement=[100, 0, 0])
    publish("arm", {"bbox": box, "mass_properties": mass},
            mate=mate(to="base", anchor=[0, 0, 0], target=[0, 0, 10]))
"""


def test_a_run_reports_placed_and_mated_dict_parts_and_the_assembly_at_their_positions(tmp_path):
    (tmp_path / "design.py").write_text(_DESIGN, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}

    result = subprocess.run(
        [sys.executable, "-m", "cadx.cli", "run", "design.py"], cwd=tmp_path, env=env, text=True, capture_output=True
    )

    assert result.returncode == 0, result.stdout + result.stderr
    run_dir = tmp_path / json.loads(result.stdout)["artifact_dir"]
    spatial = json.loads((run_dir / "spatial.json").read_text(encoding="utf-8"))
    objects = {obj["label"]: obj for obj in spatial["objects"]}
    assert objects["base"]["mass_properties"]["center_of_mass"] == [105.0, 5.0, 5.0]
    assert objects["arm"]["bbox"]["min"] == [100.0, 0.0, 10.0]
    assert objects["arm"]["mass_properties"]["center_of_mass"] == [105.0, 5.0, 15.0]
    assert spatial["assembly"]["center_of_mass"] == [105.0, 5.0, 10.0]
