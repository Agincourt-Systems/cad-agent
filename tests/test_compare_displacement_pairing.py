"""ADR 0080: detected features left over by geometric pairing pair by least displacement.

Pass two makes as many pairs per (kind, source_object) group as same-id
pairing would, choosing them to minimise the total squared displacement of
the centers; same-id pairs win ties. Kernel-free: both runs are hand-written
``spatial.json`` files shaped like the inspector's records.
"""

import itertools
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

from cadx.compare import compare_runs

PITCH = 10.0


def _hole(n, x, y=10.0, *, label="plate", diameter=5.0, **overrides):
    record = {
        "id": f"feat.auto_{label}_cylindrical_hole_{n}",
        "kind": "cylindrical_hole",
        "source_object": f"obj.{label}",
        "center": [x, y, 2.0],
        "axis": [0.0, 0.0, 1.0],
        "diameter": diameter,
        "through": True,
        "detected": True,
    }
    record.update(overrides)
    return record


def _hid(n, label="plate"):
    return f"feat.auto_{label}_cylindrical_hole_{n}"


def _write_runs(tmp_path, left_features, right_features):
    runs = []
    for name, features in (("left", left_features), ("right", right_features)):
        run = tmp_path / name
        run.mkdir(parents=True)
        objects = [{"id": "obj.plate", "bbox": {"min": [0, 0, 0], "max": [80, 20, 4], "size": [80, 20, 4]}}]
        spatial = {"objects": objects, "features": list(features)}
        (run / "spatial.json").write_text(json.dumps(spatial), encoding="utf-8")
        runs.append(run)
    return runs


def _features(tmp_path, left, right):
    return compare_runs(*_write_runs(tmp_path, left, right))["changes"]["features"]


def _pairs(features, left_ids):
    """Left id to right id for every paired left record."""

    removed = set(features["removed"])
    return {lid: features["renumbered"].get(lid, lid) for lid in left_ids if lid not in removed}


# --- the reported case and its neighbours ------------------------------------


def test_hole_removed_first_with_the_others_moved_pairs_by_displacement(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0), _hole(3, 50.0), _hole(4, 70.0)]
    right = [_hole(1, 35.0), _hole(2, 55.0), _hole(3, 75.0)]
    features = _features(tmp_path, left, right)

    assert features["removed"] == [_hid(1)] and features["added"] == []
    assert features["renumbered"] == {_hid(2): _hid(1), _hid(3): _hid(2), _hid(4): _hid(3)}
    for lid in (_hid(2), _hid(3), _hid(4)):
        center = features["changed"][lid]["center"]
        assert center["right"][0] - center["left"][0] == pytest.approx(5.0)


def test_each_object_group_is_paired_on_its_own(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0), _hole(1, 10.0, label="tab"), _hole(2, 30.0, label="tab")]
    right = [
        _hole(1, 0.0), _hole(2, 12.0), _hole(3, 32.0),
        _hole(1, 0.0, label="tab"), _hole(2, 13.0, label="tab"), _hole(3, 33.0, label="tab"),
    ]
    features = _features(tmp_path, left, right)

    assert features["added"] == [_hid(1), _hid(1, "tab")]
    assert features["renumbered"] == {
        _hid(1): _hid(2), _hid(2): _hid(3), _hid(1, "tab"): _hid(2, "tab"), _hid(2, "tab"): _hid(3, "tab"),
    }


def test_half_pitch_tie_resolves_to_the_id_pairing(tmp_path):
    # Left 0, 10, 20; right -5, 5, 15, 25. Pairing 0->-5, 10->5, 20->15 (ids
    # kept) and 0->5, 10->15, 20->25 (all renumbered) both total 75.
    left = [_hole(1, 0.0), _hole(2, 10.0), _hole(3, 20.0)]
    right = [_hole(1, -5.0), _hole(2, 5.0), _hole(3, 15.0), _hole(4, 25.0)]
    features = _features(tmp_path, left, right)

    assert features["renumbered"] == {}
    assert features["added"] == [_hid(4)]


def test_tie_result_does_not_depend_on_input_order_or_hash_seed(tmp_path):
    left = [_hole(n, x) for n, x in ((1, 0.0), (2, 10.0), (3, 20.0), (4, 30.0))]
    right = [_hole(n, x) for n, x in ((1, -5.0), (2, 5.0), (3, 15.0), (4, 25.0), (5, 35.0), (6, 45.0))]
    runs = _write_runs(tmp_path, left, right)
    reversed_runs = _write_runs(tmp_path / "reversed", left[::-1], right[::-1])
    repo_src = str(Path(__file__).resolve().parents[1] / "src")
    script = (
        "import json, sys; from pathlib import Path; from cadx.compare import compare_runs; "
        "print(json.dumps(compare_runs(Path(sys.argv[1]), Path(sys.argv[2]))['changes']))"
    )

    outputs = set()
    for seed, (left_run, right_run) in itertools.product(("1", "2", "3"), (runs, reversed_runs)):
        env = {**os.environ, "PYTHONPATH": repo_src, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-c", script, str(left_run), str(right_run)],
            env=env, text=True, capture_output=True, check=True,
        )
        outputs.add(done.stdout)
    assert len(outputs) == 1


# --- the common edits keep the id pairing ------------------------------------


def _datum(n, center, normal, area):
    return {
        "id": f"feat.auto_plate_planar_datum_{n}", "kind": "planar_datum", "source_object": "obj.plate",
        "center": center, "normal": normal, "area": area, "detected": True,
    }


# The full output of ADR 0071's code for the case below, generated before
# ADR 0080 was implemented (runs' "left" and "right" paths removed).
_PASS_ONE_ONLY_OUTPUT = (
    '{"status": "ok", "changes": {"objects": {"obj.plate": {"bbox.size": [0, 0, 0], "bbox.min": [0, 0, 0], '
    '"bbox.max": [0, 0, 0], "bbox.center": [0.0, 0.0, 0.0]}}, "objects_added": [], "objects_removed": [], '
    '"features": {"added": ["feat.auto_plate_cylindrical_hole_1"], "removed": [], "changed": '
    '{"feat.auto_plate_cylindrical_hole_2": {"depth": {"left": null, "right": 3.0}, "through": {"left": true, '
    '"right": false}}, "feat.auto_plate_planar_datum_1": {"area": {"left": 1541.1, "right": 1521.5}}, '
    '"feat.mount": {"center": {"left": [1.0, 2.0, 3.0], "right": [1.0, 2.0, 3.5]}}}, "renumbered": '
    '{"feat.auto_plate_cylindrical_hole_1": "feat.auto_plate_cylindrical_hole_2", '
    '"feat.auto_plate_cylindrical_hole_2": "feat.auto_plate_cylindrical_hole_3", '
    '"feat.auto_plate_cylindrical_hole_3": "feat.auto_plate_cylindrical_hole_4"}}, "checks": null}, '
    '"summary": {"identical": false, "tolerance": {"relative": 1e-06, "absolute": 1e-06}, '
    '"checks_compared": false, "counts": {"objects_added": 0, "objects_removed": 0, "objects_changed": 0, '
    '"features_added": 1, "features_removed": 0, "features_changed": 3, "checks_changed": 0, '
    '"checks_added": 0, "checks_removed": 0}}}'
)


def test_output_is_byte_identical_when_pass_one_pairs_every_record(tmp_path):
    left = [
        _datum(1, [40.0, 10.0, 4.0], [0.0, 0.0, 1.0], 1541.1), _hole(1, 10.0), _hole(2, 30.0), _hole(3, 50.0),
        {"id": "feat.mount", "kind": "cylindrical_hole", "center": [1.0, 2.0, 3.0], "diameter": 5.0},
    ]
    right = [
        _datum(1, [40.0, 10.0, 4.0], [0.0, 0.0, 1.0], 1521.5), _hole(1, 70.0), _hole(2, 10.0),
        _hole(3, 30.0, through=False, depth=3.0), _hole(4, 50.0, axis=[0.0, 0.0, -1.0]),
        {"id": "feat.mount", "kind": "cylindrical_hole", "center": [1.0, 2.0, 3.5], "diameter": 5.0},
    ]
    result = compare_runs(*_write_runs(tmp_path, left, right))
    del result["left"], result["right"]

    assert json.dumps(result) == _PASS_ONE_ONLY_OUTPUT


def _row(count, dx=0.0, dy=0.0):
    return [_hole(n, 10.0 + PITCH * (n - 1) + dx, 10.0 + dy) for n in range(1, count + 1)]


def _grid(columns, rows, dx=0.0, dy=0.0):
    return [
        _hole(1 + c + columns * r, 10.0 + PITCH * c + dx, 10.0 + PITCH * r + dy)
        for r in range(rows)
        for c in range(columns)
    ]


_GROUPS = {"2": lambda **d: _row(2, **d), "5": lambda **d: _row(5, **d), "50": lambda **d: _grid(10, 5, **d)}
_MOVES = {"small": (0.5, 0.0), "diagonal": (3.0, 4.0), "1.3_pitch": (13.0, 0.0), "2.7_pitch": (27.3, -6.1)}
# A row moved one pitch across itself does not coincide with itself; a grid
# would (pass one; see the limit test).
_RIGID_CASES = [(group, move) for group in _GROUPS for move in _MOVES] + [("2", "one_pitch_across"), ("5", "one_pitch_across")]
_MOVES["one_pitch_across"] = (0.0, PITCH)


@pytest.mark.parametrize(("group", "move"), _RIGID_CASES)
def test_rigid_move_gives_the_id_pairing(tmp_path, group, move):
    dx, dy = _MOVES[move]
    left, right = _GROUPS[group](), _GROUPS[group](dx=dx, dy=dy)
    features = _features(tmp_path, left, right)

    assert features["added"] == features["removed"] == []
    assert features["renumbered"] == {}
    assert sorted(features["changed"]) == sorted(record["id"] for record in left)
    for record in left:
        change = features["changed"][record["id"]]
        assert list(change) == ["center"]
        assert change["center"]["right"][0] - change["center"]["left"][0] == pytest.approx(dx)
        assert change["center"]["right"][1] - change["center"]["left"][1] == pytest.approx(dy)


def test_200_hole_plate_moved_by_2_7_pitches_gives_the_id_pairing(tmp_path):
    # 200, not 500, to keep the fast suite fast: pass one alone takes about
    # 3.5 s on 500 x 500 records (ADR 0080 After Action Report).
    left, right = _grid(20, 10), _grid(20, 10, dx=27.3, dy=3.1)
    features = _features(tmp_path, left, right)

    assert features["renumbered"] == {} and features["added"] == features["removed"] == []
    assert len(features["changed"]) == 200


def test_200_hole_plate_with_a_hole_added_first_and_the_rest_moved(tmp_path):
    left = _grid(20, 10)
    moved = [_hole(0, -50.0)] + _grid(20, 10, dx=2.0, dy=1.0)
    right = [_hole(n, r["center"][0], r["center"][1]) for n, r in enumerate(moved, start=1)]
    features = _features(tmp_path, left, right)

    assert features["added"] == [_hid(1)] and features["removed"] == []
    assert features["renumbered"] == {_hid(n): _hid(n + 1) for n in range(1, 201)}


def test_widened_plate_keeps_the_id_pairing(tmp_path):
    left = _row(6)
    right = [_hole(n, record["center"][0] * 1.4) for n, record in enumerate(left, start=1)]
    features = _features(tmp_path, left, right)

    assert features["added"] == features["removed"] == [] and features["renumbered"] == {}
    assert sorted(features["changed"]) == sorted(record["id"] for record in left)


def test_one_removed_and_another_added_elsewhere_stays_removed_plus_added(tmp_path):
    left = [_hole(1, 10.0), _hole(2, 30.0), _hole(3, 50.0), _hole(4, 70.0)]
    right = [_hole(1, 10.0), _hole(2, 50.0), _hole(3, 70.0), _hole(4, 90.0)]
    features = _features(tmp_path, left, right)

    assert features["removed"] == [_hid(2)] and features["added"] == [_hid(4)]
    assert features["changed"] == {}


def test_a_pair_needs_the_same_shape_unless_the_ids_match(tmp_path):
    # Swapping partners would move each hole by 1 mm instead of 9 mm, but a
    # 5 mm hole is not an 8 mm hole moved.
    left = [_hole(1, 0.0), _hole(2, 10.0, diameter=8.0)]
    right = [_hole(1, 9.0), _hole(2, 1.0, diameter=8.0)]
    features = _features(tmp_path, left, right)

    assert features["renumbered"] == {}
    assert sorted(features["changed"]) == [_hid(1), _hid(2)]


def test_resized_and_moved_holes_keep_the_id_pairing(tmp_path):
    left = [_hole(n, x) for n, x in ((1, 10.0), (2, 30.0), (3, 50.0))]
    right = [_hole(n, x, diameter=6.0) for n, x in ((1, 12.0), (2, 36.0), (3, 60.0))]
    features = _features(tmp_path, left, right)

    assert features["renumbered"] == {} and features["added"] == features["removed"] == []
    assert all(set(change) == {"center", "diameter"} for change in features["changed"].values())


def test_record_with_an_unusable_center_pairs_only_by_its_id(tmp_path):
    # Pass one cannot pair hole 1 (y differs); pass two must not use its
    # center. NaN can no longer be read from spatial.json (ADR 0084), so the
    # unusable component is null.
    left = [_hole(1, 0.0, center=[None, 50.0, 2.0]), _hole(2, 30.0)]
    right = [_hole(1, 31.0), _hole(2, 0.5)]
    features = _features(tmp_path, left, right)

    assert features["renumbered"] == {}
    assert sorted(features["changed"]) == [_hid(1), _hid(2)]


def test_same_id_without_a_center_pairs(tmp_path):
    left = [_hole(1, 0.0, diameter=5.0), _hole(2, 0.0, center=[1.0, 2.0])]
    right = [_hole(1, 0.0, diameter=6.0), _hole(2, 0.0, center=[1.0, 2.0, 3.0])]
    del left[0]["center"], right[0]["center"]
    features = _features(tmp_path, left, right)

    assert features["changed"] == {
        _hid(1): {"diameter": {"left": 5.0, "right": 6.0}},
        _hid(2): {"center": {"left": [1.0, 2.0], "right": [1.0, 2.0, 3.0]}},
    }
    assert features["added"] == features["removed"] == []


# --- properties against brute force --------------------------------------------


def _optimum(left, right):
    """Least (total squared displacement, id mismatches) over allowed pairings."""

    common = {r["id"] for r in left} & {r["id"] for r in right}
    k = len(common)
    best = None
    for chosen in itertools.combinations(left, k):
        for partners in itertools.permutations(right, k):
            if any(a["id"] != b["id"] and a["diameter"] != b["diameter"] for a, b in zip(chosen, partners, strict=True)):
                continue
            cost = (
                sum((a["center"][0] - b["center"][0]) ** 2 + (a["center"][1] - b["center"][1]) ** 2
                    for a, b in zip(chosen, partners, strict=True)),
                sum(a["id"] != b["id"] for a, b in zip(chosen, partners, strict=True)),
            )
            best = cost if best is None or cost < best else best
    return k, best


def _random_side(rng, count):
    ids = sorted(rng.sample(range(1, 7), count))
    return [_hole(n, float(rng.randrange(0, 60)), float(rng.randrange(0, 20)), diameter=rng.choice((5.0, 6.0)))
            for n in ids]


def test_pairing_is_the_least_displacement_with_the_id_pairing_count(tmp_path):
    rng = random.Random(80)
    checked = 0
    while checked < 60:
        left, right = _random_side(rng, rng.randint(1, 4)), _random_side(rng, rng.randint(1, 5))
        if any(a["center"] == b["center"] and a["diameter"] == b["diameter"] for a in left for b in right):
            continue  # pass one would pair it; this test is about pass two
        checked += 1
        k, best = _optimum(left, right)
        features = _features(tmp_path / str(checked), left, right)
        pairs = _pairs(features, [r["id"] for r in left])
        by_id = {r["id"]: r for r in right}
        lefts = {r["id"]: r for r in left}

        assert len(pairs) == k
        assert len(features["added"]) + len(features["removed"]) == len(left) + len(right) - 2 * k
        achieved = (
            sum((lefts[a]["center"][0] - by_id[b]["center"][0]) ** 2
                + (lefts[a]["center"][1] - by_id[b]["center"][1]) ** 2 for a, b in pairs.items()),
            sum(a != b for a, b in pairs.items()),
        )
        assert achieved == best, (left, right)


# --- limits (ADR 0080 point 6) -------------------------------------------------


def test_limit_added_hole_with_a_move_larger_than_half_the_pitch(tmp_path):
    # Truth: a hole added at 0 and the others moved by 30 to 40, 60, 80. The
    # shorter total move (10->0, 30->40, 50->60) wins, so 80 is "added".
    left = [_hole(1, 10.0), _hole(2, 30.0), _hole(3, 50.0)]
    right = [_hole(1, 0.0), _hole(2, 40.0), _hole(3, 60.0), _hole(4, 80.0)]
    features = _features(tmp_path, left, right)

    assert features["added"] == [_hid(4)]
    assert features["renumbered"] == {}


def test_limit_row_moved_by_exactly_one_pitch_is_paired_by_pass_one(tmp_path):
    features = _features(tmp_path, _row(4), _row(4, dx=PITCH))

    assert features["removed"] == [_hid(1)] and features["added"] == [_hid(4)]
    assert features["renumbered"] == {_hid(2): _hid(1), _hid(3): _hid(2), _hid(4): _hid(3)}
    assert features["changed"] == {}


# --- Size limit (ADR 0080 addendum) -------------------------------------------


def test_group_over_the_size_limit_falls_back_to_the_id_pairing(tmp_path, monkeypatch):
    # The assignment is cubic in the group size, so a group over the limit
    # pairs by id as ADR 0071 did. With the limit lowered to 6, the 3-left,
    # 4-right group (a 4 x 4 problem) is still solved and the 6-left, 7-right
    # group (7 x 7) is not.
    import cadx.compare

    monkeypatch.setattr(cadx.compare, "ASSIGNMENT_SIZE_LIMIT", 6)
    small_left = [_hole(n, x) for n, x in ((1, 10.0), (2, 30.0), (3, 50.0))]
    small_right = [_hole(n, x) for n, x in ((1, 0.0), (2, 15.0), (3, 35.0), (4, 55.0))]
    big_left = [_hole(n, 10.0 + 20.0 * (n - 1), label="rail") for n in range(1, 7)]
    big_right = [_hole(1, 0.0, label="rail")] + [_hole(n + 1, 15.0 + 20.0 * (n - 1), label="rail") for n in range(1, 7)]

    features = _features(tmp_path, small_left + big_left, small_right + big_right)

    # Under the limit: the added hole is the one at x = 0 (displacement pairing).
    assert _hid(1) in features["added"]
    assert features["renumbered"] == {_hid(n): _hid(n + 1) for n in (1, 2, 3)}
    # Over the limit: each id keeps its number, so the last one is "added".
    assert _hid(7, "rail") in features["added"]
    assert _hid(1, "rail") not in features["added"]
    assert all("rail" not in left_id for left_id in features["renumbered"])
    assert features["removed"] == []


def test_600_hole_group_with_a_hole_added_first_pairs_by_displacement(tmp_path):
    # 601 rows: over the 500 the dense solver was limited to, so before the
    # sparse solver this group paired by id and every hole was "changed".
    left = _grid(30, 20)
    moved = [_hole(0, -50.0)] + _grid(30, 20, dx=2.0, dy=1.0)
    right = [_hole(n, r["center"][0], r["center"][1]) for n, r in enumerate(moved, start=1)]
    features = _features(tmp_path, left, right)

    assert features["added"] == [_hid(1)] and features["removed"] == []
    assert features["renumbered"] == {_hid(n): _hid(n + 1) for n in range(1, 601)}


def test_default_size_limit_bounds_the_assignment_cost():
    # The sparse solver's worst measured group takes about 4 s at 2,500 rows
    # and 6 s at 3,000 on the reference machine; the dense solver, cubic,
    # takes 1.5 s at 400 and 25 s at 1,024, so it stays at about 500.
    from cadx.compare import ASSIGNMENT_SIZE_LIMIT, DENSE_SIZE_LIMIT

    assert 2000 <= ASSIGNMENT_SIZE_LIMIT <= 3000
    assert 200 < DENSE_SIZE_LIMIT <= 600
