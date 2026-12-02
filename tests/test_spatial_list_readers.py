"""A ``spatial.json`` whose object or feature list is not a list is a named
error in every reader outside the requirement checks too (LOG 2026-12-01,
proposal C6): the DFM rules, ``cadx bom``, ``cadx render``, ``cadx shots``,
and ``cadx.shared.object_index``. Before this fix each raised ``TypeError``
from iterating ``None``, or iterated a string's characters.

A missing key still means "nothing published". Kernel-free: every run here
has either no exports or exports the reader never reaches.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.bom import build_bom
from cadx.check_refs import SpatialFactsError
from cadx.evaluate import evaluate_run
from cadx.renderer import render_run, render_shots
from cadx.shared import object_index


NO_OBJECTS = "spatial.json has no object list: 'objects' is null"
NO_FEATURES = "spatial.json has no feature list: 'features' is null"

PLATE = {
    "id": "obj.plate",
    "label": "plate",
    "bbox": {"min": [0, 0, 0], "max": [40, 40, 2], "size": [40, 40, 2]},
    "topology": {"faces": 6, "edges": 12},
}
HOLE = {
    "id": "feat.h",
    "kind": "cylindrical_hole",
    "diameter": 4.0,
    "axis": [0, 0, 1],
    "center": [20, 20, 1],
    "source_object": "obj.plate",
}

# Each case: the spatial payload and the message its bad list must produce.
_BAD_LISTS = [
    ({"objects": None, "features": [HOLE]}, NO_OBJECTS),
    ({"objects": [PLATE], "features": None}, NO_FEATURES),
    ({"objects": "plate", "features": [HOLE]}, "spatial.json has no object list: 'objects' is str"),
    ({"objects": [PLATE], "features": {"feat.h": HOLE}}, "spatial.json has no feature list: 'features' is dict"),
]
_IDS = ["null-objects", "null-features", "string-objects", "mapping-features"]


def _run_dir(tmp_path: Path, spatial: dict, exports: list[dict] | None = None) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    diagnostics = {"status": "ok", "exports": exports or []}
    (run_dir / "diagnostics.json").write_text(json.dumps(diagnostics), encoding="utf-8")
    return run_dir


# ---------------------------------------------------------------- object_index


def test_object_index_rejects_a_non_list_object_list():
    with pytest.raises(SpatialFactsError) as raised:
        object_index({"objects": None})
    assert str(raised.value) == NO_OBJECTS


def test_object_index_of_a_missing_list_is_empty():
    assert object_index({}) == {}
    assert object_index({"objects": [PLATE]}) == {"plate": PLATE}


def test_spatial_facts_error_is_the_name_the_evaluator_and_check_refs_use():
    """One class: catching it under any import path catches what any reader raises."""

    from cadx import check_refs, evaluate, shared

    assert shared.SpatialFactsError is SpatialFactsError
    assert evaluate.SpatialFactsError is SpatialFactsError
    assert check_refs.spatial_list is shared.spatial_list
    with pytest.raises(shared.SpatialFactsError):
        check_refs.checked_object_index({"objects": 3})


# ---------------------------------------------------------------- manufacturability


@pytest.mark.parametrize(("spatial", "message"), _BAD_LISTS, ids=_IDS)
def test_manufacturability_check_names_the_bad_list(tmp_path, spatial, message):
    run_dir = _run_dir(tmp_path, spatial)
    (run_dir / "bends.json").write_text(json.dumps({"bends": []}), encoding="utf-8")
    requirements = tmp_path / "requirements.yaml"
    check = {"id": "dfm", "type": "manufacturability", "rules": [{"rule": "hole_to_edge"}]}
    requirements.write_text(json.dumps({"checks": [check]}), encoding="utf-8")

    evaluate_run(run_dir, requirements)

    record = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"][0]
    assert record["status"] == "fail"
    assert record["error"] == message


def test_manufacturability_with_missing_lists_passes_with_nothing_to_check():
    from cadx.dfm import evaluate_manufacturability

    result = evaluate_manufacturability({}, {"id": "dfm", "rules": [{"rule": "hole_to_edge"}]})

    assert result["status"] == "pass"
    assert result["violations"] == []


# ---------------------------------------------------------------- bom


@pytest.mark.parametrize(("spatial", "message"), _BAD_LISTS, ids=_IDS)
def test_bom_names_the_bad_list_and_writes_nothing(tmp_path, spatial, message):
    run_dir = _run_dir(tmp_path, spatial)

    with pytest.raises(SpatialFactsError) as raised:
        build_bom(run_dir)

    assert str(raised.value) == message
    assert not (run_dir / "bom.json").exists()
    assert not (run_dir / "bom.csv").exists()


def test_bom_with_missing_lists_has_no_rows(tmp_path):
    payload = build_bom(_run_dir(tmp_path, {}))

    assert payload["status"] == "ok"
    assert payload["rows"] == 0


# ---------------------------------------------------------------- render


@pytest.mark.parametrize(("spatial", "message"), _BAD_LISTS, ids=_IDS)
def test_render_names_the_bad_list_once_before_any_output(tmp_path, spatial, message):
    """One error for the run, not one ``render_view_failed`` warning per view.

    The run has STEP and STL exports, so a renderer that read ``spatial.json``
    only after starting its views would attempt them (and, under
    ``--block-kernel``, fail on the build123d import) before reaching the list.
    """

    exports = [
        {"format": "step", "label": "plate", "path": "plate.step"},
        {"format": "stl", "label": "plate", "path": "plate.stl"},
    ]
    run_dir = _run_dir(tmp_path, spatial, exports)

    with pytest.raises(SpatialFactsError) as raised:
        render_run(run_dir)

    assert str(raised.value) == message
    assert not (run_dir / "views").exists()


def test_render_with_missing_lists_draws_the_contact_sheet(tmp_path):
    pytest.importorskip("PIL")

    payload = render_run(_run_dir(tmp_path, {}))

    assert payload["status"] == "ok"
    assert Path(payload["contact_sheet"]).is_file()


@pytest.mark.parametrize(
    "objects", [None, "plate", {"plate": PLATE}], ids=["null", "string", "mapping"]
)
def test_shots_name_the_bad_object_list_before_any_shot(tmp_path, objects):
    """``shots`` reads only the object list (for each part's appearance)."""

    run_dir = _run_dir(
        tmp_path,
        {"objects": objects, "features": []},
        [{"format": "stl", "label": "plate", "path": "plate.stl"}],
    )

    with pytest.raises(SpatialFactsError) as raised:
        render_shots(run_dir)

    shown = "null" if objects is None else type(objects).__name__
    assert str(raised.value) == f"spatial.json has no object list: 'objects' is {shown}"
    assert not (run_dir / "views").exists()
