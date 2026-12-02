"""Pass two of ``cadx compare`` (ADR 0080) solved without the dense matrix.

``_SparseAssignment`` solves the same exactly-k assignment as
``_dense_displacement_pairs`` over a sparse set of candidate pairs, proves the
result optimal over all pairs by pricing, and reports whether the optimum is
the only one. These tests compare it with an exhaustive search on small
random groups (optimum and uniqueness), with the dense solver, and check how
``_group_displacement_pairs`` combines the two. The candidate counts are
lowered in some tests so that the optimum is missing from the first
candidates and pricing has to find it.
"""

import itertools
import random

import pytest

import cadx.compare as compare
from cadx.compare import _dense_displacement_pairs, _group_displacement_pairs, _SparseAssignment


def _hole(n, x, y, diameter=5.0):
    return {
        "id": f"feat.auto_plate_cylindrical_hole_{n:03d}", "kind": "cylindrical_hole",
        "source_object": "obj.plate", "center": [x, y, 2.0], "diameter": diameter, "detected": True,
    }


def _allowed(left, right):
    if left["id"] == right["id"]:
        return True
    a, b = left.get("center"), right.get("center")
    return a is not None and b is not None and len(a) == len(b) and left["diameter"] == right["diameter"]


def _cost(left, right):
    """Exact (squared displacement, id mismatch) of one pair; 0 without centers (ADR 0080 point 3)."""

    a, b = left.get("center"), right.get("center")
    squared = 0.0
    if a is not None and b is not None and len(a) == len(b):
        squared = sum((p - q) ** 2 for p, q in zip(a, b, strict=True))
    return squared, int(left["id"] != right["id"])


def _optimal_pair_sets(lefts, rights, k):
    """Every pair set of size k that reaches the least (displacement, mismatches)."""

    best, sets = None, set()
    for chosen in itertools.combinations(lefts, k):
        for partners in itertools.permutations(rights, k):
            pairs = list(zip(chosen, partners, strict=True))
            if not all(_allowed(a, b) for a, b in pairs):
                continue
            costs = [_cost(a, b) for a, b in pairs]
            total = (sum(c[0] for c in costs), sum(c[1] for c in costs))
            pair_set = frozenset((a["id"], b["id"]) for a, b in pairs)
            if best is None or total < best:
                best, sets = total, {pair_set}
            elif total == best:
                sets.add(pair_set)
    return sets


def _random_group(rng, largest):
    lefts_ids = sorted(rng.sample(range(1, 2 * largest), rng.randint(1, largest)))
    rights_ids = sorted(rng.sample(range(1, 2 * largest), rng.randint(1, largest)))
    span = rng.choice((3, 6, 40))  # small spans make exact ties likely
    diameters = rng.choice(((5.0,), (5.0, 6.0)))

    def side(ids):
        return [_hole(n, float(rng.randrange(span)), float(rng.randrange(span)), rng.choice(diameters)) for n in ids]

    lefts, rights = side(lefts_ids), side(rights_ids)
    if rng.random() < 0.2:
        del lefts[rng.randrange(len(lefts))]["center"]
    if rng.random() < 0.2:
        del rights[rng.randrange(len(rights))]["center"]
    if rng.random() < 0.1:
        rights[0]["center"] = [1.0, 2.0]
    return lefts, rights, len(set(lefts_ids) & set(rights_ids))


@pytest.mark.parametrize(("neighbours", "partner_neighbours", "per_round"), [(20, 6, 2), (1, 0, 2), (0, 0, 1)])
def test_sparse_optimum_and_uniqueness_match_exhaustive_search(monkeypatch, neighbours, partner_neighbours, per_round):
    # With no neighbours the first candidates are the same-id pairs alone;
    # every other optimal pair must come from pricing, one per row and round.
    monkeypatch.setattr(_SparseAssignment, "_NEIGHBOURS", neighbours)
    monkeypatch.setattr(_SparseAssignment, "_PARTNER_NEIGHBOURS", partner_neighbours)
    monkeypatch.setattr(_SparseAssignment, "_ADD_PER_ROUND", per_round)
    rng = random.Random(80 + neighbours)
    checked = ties = 0
    while checked < 250:
        lefts, rights, k = _random_group(rng, 5)
        if not k:
            continue
        checked += 1
        optimal = _optimal_pair_sets(lefts, rights, k)

        result = _SparseAssignment(lefts, rights, k).solve()

        assert result is not None
        pairs, unique = result
        assert frozenset(pairs) in optimal, (lefts, rights)
        assert unique == (len(optimal) == 1), (lefts, rights)
        ties += not unique
    assert ties > 20  # the tie path is exercised


def _total(lefts, rights, pairs):
    left_of, right_of = {f["id"]: f for f in lefts}, {f["id"]: f for f in rights}
    costs = [_cost(left_of[a], right_of[b]) for a, b in pairs]
    return sum(c[0] for c in costs), sum(c[1] for c in costs)


@pytest.mark.parametrize("neighbours", [20, 1])
def test_sparse_agrees_with_dense_on_larger_groups(monkeypatch, neighbours):
    monkeypatch.setattr(_SparseAssignment, "_NEIGHBOURS", neighbours)
    monkeypatch.setattr(_SparseAssignment, "_PARTNER_NEIGHBOURS", 0)
    rng = random.Random(neighbours)
    for _ in range(60):
        lefts, rights, k = _random_group(rng, 30)
        if not k:
            continue
        pairs, unique = _SparseAssignment(lefts, rights, k).solve()
        dense = _dense_displacement_pairs(lefts, rights, k)
        assert _total(lefts, rights, pairs) == _total(lefts, rights, dense)
        if unique:
            assert sorted(pairs) == sorted(dense)


def _tied_group():
    # One id is shared, so one pair is made. Left hole 1 (x = 0) to right
    # hole 3 (x = -5) or to right hole 4 (x = 5): equal displacement, both
    # renumbered, so the two optima tie exactly.
    lefts = [_hole(1, 0.0, 0.0), _hole(2, 100.0, 0.0)]
    rights = [_hole(2, 200.0, 0.0), _hole(3, -5.0, 0.0), _hole(4, 5.0, 0.0)]
    return lefts, rights


def test_tied_group_up_to_the_dense_limit_takes_the_dense_result(monkeypatch):
    lefts, rights = _tied_group()
    _, unique = _SparseAssignment(lefts, rights, 1).solve()
    assert unique is False

    assert _group_displacement_pairs(lefts, rights) == _dense_displacement_pairs(lefts, rights, 1)


def test_tied_group_with_every_record_paired_takes_the_dense_result():
    # Every id on both sides, so both solvers shift by the mean displacement.
    # Holes 3 and 4 land on 1 and 2's old places; holes 1 and 2 can take
    # 3 and 4's new places either way at equal cost and equal mismatches.
    lefts = [_hole(1, 0.0, 0.0), _hole(2, 10.0, 0.0), _hole(3, 100.0, 0.0), _hole(4, 200.0, 0.0)]
    rights = [_hole(1, 100.0, 0.0), _hole(2, 200.0, 0.0), _hole(3, 5.0, 5.0), _hole(4, 5.0, -5.0)]
    sparse, unique = _SparseAssignment(lefts, rights, 4).solve()
    assert unique is False and len(_optimal_pair_sets(lefts, rights, 4)) == 2

    assert _group_displacement_pairs(lefts, rights) == _dense_displacement_pairs(lefts, rights, 4)


def test_tied_group_over_the_dense_limit_keeps_the_sparse_result(monkeypatch):
    lefts, rights = _tied_group()
    monkeypatch.setattr(compare, "DENSE_SIZE_LIMIT", 0)
    sparse, _ = _SparseAssignment(lefts, rights, 1).solve()

    assert _group_displacement_pairs(lefts, rights) == sparse


def test_solver_over_its_work_budget_falls_back(monkeypatch):
    # A rigid move by 2.5 pitches: the displacement pairing keeps the ids.
    lefts = [_hole(n, 10.0 * n, 0.0) for n in range(1, 9)]
    rights = [_hole(1, -30.0, 0.0)] + [_hole(n + 1, 10.0 * n + 25.0, 0.0) for n in range(1, 9)]
    monkeypatch.setattr(_SparseAssignment, "_WORK_LIMIT", 1)
    assert _SparseAssignment(lefts, rights, 8).solve() is None

    # Up to the dense limit the dense solver decides.
    assert sorted(_group_displacement_pairs(lefts, rights)) == sorted(_dense_displacement_pairs(lefts, rights, 8))
    # Over it, the group pairs by id, as over ASSIGNMENT_SIZE_LIMIT.
    monkeypatch.setattr(compare, "DENSE_SIZE_LIMIT", 0)
    ids = [f["id"] for f in lefts]
    assert _group_displacement_pairs(lefts, rights) == list(zip(ids, ids, strict=True))


def test_pricing_rounds_exhausted_falls_back(monkeypatch):
    lefts = [_hole(n, 10.0 * n, 0.0) for n in range(1, 6)]
    rights = [_hole(n + 1, 10.0 * n + 3.0, 0.0) for n in range(1, 6)]
    monkeypatch.setattr(_SparseAssignment, "_NEIGHBOURS", 0)
    monkeypatch.setattr(_SparseAssignment, "_PARTNER_NEIGHBOURS", 0)
    monkeypatch.setattr(_SparseAssignment, "_PRICING_ROUNDS", 0)

    assert _SparseAssignment(lefts, rights, 4).solve() is None
