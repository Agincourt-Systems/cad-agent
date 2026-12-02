"""A malformed entry of ``spatial.json`` ``objects`` or ``features`` is a
named error in every reader (LOG 2026-12-01, proposal D5).

Before this fix an entry that is not a mapping, or an object without a
string ``label``, raised ``AttributeError``, ``KeyError`` or ``TypeError``
inside ``cadx bom``, ``cadx render``, ``cadx shots``, the DFM rules,
``cadx.shared.object_index`` and the requirement checks. Now
``cadx.shared.spatial_list``, which every reader goes through, names the
list, the index and the problem. A feature without an ``id`` stays valid
(``compare`` and the feature checks skip it). Kernel-free.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cadx.bom import build_bom
from cadx.evaluate import evaluate_run
from cadx.renderer import render_run, render_shots
from cadx.shared import SpatialFactsError, object_index, spatial_list

from test_spatial_list_errors import _FEATURE_CHECKS, _OBJECT_CHECKS


PLATE = {"id": "obj.plate", "label": "plate", "bbox": {"min": [0, 0, 0], "max": [10, 10, 10], "size": [10, 10, 10]}}
HOLE = {"id": "feat.h", "kind": "cylindrical_hole", "diameter": 6.0, "axis": [0, 0, 1], "center": [5, 5, 0]}

# Each case: the spatial payload, the list it breaks, and the message it must produce.
_BAD_OBJECTS = [
    ({"objects": [PLATE, None]}, "spatial.json objects[1] is null, not an object"),
    ({"objects": ["plate"]}, "spatial.json objects[0] is str, not an object"),
    ({"objects": [PLATE, PLATE, 7]}, "spatial.json objects[2] is int, not an object"),
    ({"objects": [[PLATE]]}, "spatial.json objects[0] is list, not an object"),
    ({"objects": [{"id": "obj.plate", "bbox": PLATE["bbox"]}]}, 'spatial.json objects[0] has no "label"'),
    ({"objects": [{**PLATE, "label": None}]}, 'spatial.json objects[0] "label" is null, not a string'),
    ({"objects": [{**PLATE, "label": ["plate"]}]}, 'spatial.json objects[0] "label" is list, not a string'),
]
_OBJECT_IDS = ["null", "string", "number", "list", "no-label", "null-label", "list-label"]

_BAD_FEATURES = [
    ({"objects": [PLATE], "features": [HOLE, None]}, "spatial.json features[1] is null, not an object"),
    ({"objects": [PLATE], "features": ["feat.h"]}, "spatial.json features[0] is str, not an object"),
    ({"objects": [PLATE], "features": [3.5]}, "spatial.json features[0] is float, not an object"),
    ({"objects": [PLATE], "features": [[HOLE]]}, "spatial.json features[0] is list, not an object"),
]
_FEATURE_IDS = ["null", "string", "number", "list"]

_DFM_CHECK = {"id": "dfm", "type": "manufacturability", "rules": [{"rule": "hole_to_edge"}, {"rule": "min_web"}]}


def _run_dir(tmp_path: Path, spatial: dict, exports: list[dict] | None = None) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
    diagnostics = {"status": "ok", "exports": exports or []}
    (run_dir / "diagnostics.json").write_text(json.dumps(diagnostics), encoding="utf-8")
    (run_dir / "bends.json").write_text(json.dumps({"bends": []}), encoding="utf-8")
    return run_dir


def _evaluate(tmp_path: Path, spatial: dict, checks: list[dict]) -> dict[str, dict]:
    run_dir = _run_dir(tmp_path, spatial)
    requirements = tmp_path / "requirements.yaml"
    requirements.write_text(json.dumps({"checks": checks}), encoding="utf-8")
    evaluate_run(run_dir, requirements)
    records = json.loads((run_dir / "checks.json").read_text(encoding="utf-8"))["checks"]
    return {record["id"]: record for record in records}


# ---------------------------------------------------------------- spatial_list and object_index


@pytest.mark.parametrize(("spatial", "message"), _BAD_OBJECTS, ids=_OBJECT_IDS)
def test_object_index_names_the_bad_entry(spatial, message):
    with pytest.raises(SpatialFactsError) as raised:
        object_index(spatial)
    assert str(raised.value) == message


@pytest.mark.parametrize(("spatial", "message"), _BAD_FEATURES, ids=_FEATURE_IDS)
def test_spatial_list_names_the_bad_feature_entry(spatial, message):
    with pytest.raises(SpatialFactsError) as raised:
        spatial_list(spatial, "features")
    assert str(raised.value) == message


def test_a_feature_without_id_or_kind_is_accepted():
    """Only the shape every reader relies on is required of a feature."""

    features = [HOLE, {"kind": "slot"}, {}]
    assert spatial_list({"features": features}, "features") is features


def test_an_object_needs_only_a_string_label():
    """An object's other facts are each reader's own concern; ``id`` is not required."""

    objects = [{"label": "bare"}]
    assert object_index({"objects": objects}) == {"bare": objects[0]}


def test_an_entry_appended_after_validation_is_still_checked():
    """``spatial_list`` remembers a validated list; growing it revalidates."""

    features = [HOLE]
    spatial = {"features": features}
    assert spatial_list(spatial, "features") is features
    assert spatial_list(spatial, "features") is features
    features.append(None)

    with pytest.raises(SpatialFactsError) as raised:
        spatial_list(spatial, "features")
    assert str(raised.value) == "spatial.json features[1] is null, not an object"


def test_many_validated_lists_are_each_still_checked():
    """Past the remembered-list limit, older lists are forgotten and revalidated."""

    lists = [[dict(HOLE)] for _ in range(40)]
    for features in lists:
        assert spatial_list({"features": features}, "features") is features
    lists[0][0] = None  # an in-place replacement, visible once the list is forgotten

    with pytest.raises(SpatialFactsError):
        spatial_list({"features": lists[0]}, "features")
    assert spatial_list({"features": lists[-1]}, "features") is lists[-1]


# ---------------------------------------------------------------- requirement checks


@pytest.mark.parametrize(("spatial", "message"), _BAD_OBJECTS, ids=_OBJECT_IDS)
def test_every_object_check_names_the_bad_entry(tmp_path, spatial, message):
    records = _evaluate(tmp_path, {**spatial, "features": [HOLE]}, [*_OBJECT_CHECKS, _DFM_CHECK])

    for check_id, record in records.items():
        assert record["status"] == "fail", check_id
        assert record["error"] == message, (check_id, record)


@pytest.mark.parametrize(("spatial", "message"), _BAD_FEATURES, ids=_FEATURE_IDS)
def test_every_feature_check_names_the_bad_entry(tmp_path, spatial, message):
    records = _evaluate(tmp_path, spatial, [*_FEATURE_CHECKS, _DFM_CHECK])

    for check_id, record in records.items():
        assert record["status"] == "fail", check_id
        assert record["error"] == message, (check_id, record)


def test_a_bad_feature_entry_fails_only_the_checks_that_read_features(tmp_path):
    records = _evaluate(
        tmp_path,
        {"objects": [PLATE], "features": [None]},
        [_OBJECT_CHECKS[0], _FEATURE_CHECKS[0]],
    )

    assert records["dimension"]["status"] == "pass"
    assert records["feature_count"]["error"] == "spatial.json features[0] is null, not an object"


# ---------------------------------------------------------------- bom, render, shots


@pytest.mark.parametrize(
    ("spatial", "message"), [*_BAD_OBJECTS, *_BAD_FEATURES], ids=[*_OBJECT_IDS, *("f-" + i for i in _FEATURE_IDS)]
)
def test_bom_names_the_bad_entry_and_writes_nothing(tmp_path, spatial, message):
    run_dir = _run_dir(tmp_path, spatial)

    with pytest.raises(SpatialFactsError) as raised:
        build_bom(run_dir)

    assert str(raised.value) == message
    assert not (run_dir / "bom.json").exists()
    assert not (run_dir / "bom.csv").exists()


@pytest.mark.parametrize(
    ("spatial", "message"), [*_BAD_OBJECTS, *_BAD_FEATURES], ids=[*_OBJECT_IDS, *("f-" + i for i in _FEATURE_IDS)]
)
def test_render_names_the_bad_entry_before_any_output(tmp_path, spatial, message):
    pytest.importorskip("PIL")
    run_dir = _run_dir(tmp_path, spatial)

    with pytest.raises(SpatialFactsError) as raised:
        render_run(run_dir)

    assert str(raised.value) == message
    assert not (run_dir / "views").exists()


@pytest.mark.parametrize(("spatial", "message"), _BAD_OBJECTS, ids=_OBJECT_IDS)
def test_shots_name_the_bad_object_entry_before_any_shot(tmp_path, spatial, message):
    run_dir = _run_dir(tmp_path, spatial, [{"format": "stl", "label": "plate", "path": "plate.stl"}])

    with pytest.raises(SpatialFactsError) as raised:
        render_shots(run_dir)

    assert str(raised.value) == message
    assert not (run_dir / "views").exists()
