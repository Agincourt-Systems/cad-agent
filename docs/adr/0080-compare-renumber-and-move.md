# ADR 0080 — Pair renumbered and moved features by least displacement in `cadx compare`

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md, 2026-12-01, "The 16 follow-up proposals implemented
  (ADRs 0069–0077)", out-of-scope item C14; refines ADR 0071 point 6

## Motivation

ADR 0071 pairs detection-numbered features (`detected: true` and an id
starting `feat.auto_`) in two passes. Pass one pairs records whose locating
facts (`center`, `normal`, `axis` up to sign, `diameter`, `width`) agree
within the compare tolerance. Pass two pairs the records pass one left by
identical id, kind, and `source_object`.

When one edit both renumbers and moves features, pass one finds nothing and
pass two pairs each old record with the new record that took its number.
The pinned case (`test_added_first_hole_with_the_others_moved_can_mispair`):
left holes at x = 10, 30, 50; right holes at x = 0, 15, 35, 55, where the
hole at x = 0 is new and detected first. The report says holes 1 to 3 moved
to 0, 15, 35 and hole 4 (x = 55) was added. A person reads it as a hole added
at x = 0 and three holes moved by 5 mm.

## Decision

1. **Pass two pairs by least displacement, with the id pairing's count.**
   Pass one is unchanged. Pass two replaces the id pass. It works on the
   detection-numbered records that pass one left, one **group** at a time
   (same `kind` and same `source_object`, compared with `==` as before).
   Let `k` be the number of ids present on both sides of the group: the
   number of pairs the id pass made. Pass two makes exactly `k` pairs,
   chosen as below. When `k` is 0 it pairs nothing, as the id pass did.
   Because every group gets exactly the id pass's number of pairs, `added`
   and `removed` have the same lengths as under ADR 0071; only which
   records pair changes. There is no third pass: id pairing is the tie-break
   (point 3), and the id pairs are always among the allowed pairs.
2. **Which pairs are allowed.** A left and a right record of a group may
   pair when either
   - they have the same id (every pair the id pass could make), or
   - both have a usable `center` (a list of finite numbers, the same length
     on both sides) and every other locating fact (`normal`, `axis` up to
     sign, `diameter`, `width`) agrees within the compare tolerance, as in
     pass one: the same shape, moved.

   So a hole whose diameter also changed can pair only with the record that
   has its id. A part scaled by a parameter (holes resized and moved, order
   kept) therefore gets the id pass's result, and a hole that was resized in
   place cannot be taken by a neighbouring hole of the old size.
3. **Objective and ties.** Among the sets of exactly `k` allowed pairs, pass
   two takes the one with the least total squared displacement of the
   centers. A same-id pair whose `center` is not usable on both sides counts
   as displacement 0. Among sets with equal total displacement, the one with
   the most same-id pairs wins, so in an ambiguous case (a symmetric pattern
   moved by half its pitch with a hole added at one end) the result is the
   id pairing. Squared displacement makes the identity the unique optimum
   for a rigid translation of a group with unchanged counts, and for any
   motion `r = A l + t` with `A` symmetric positive definite (a plate
   widened or scaled about any point), so the common edits keep the id
   pass's result. The costs are exact integers (each coordinate scaled by
   one power of two so that it is an integer), so ties are exact and do not
   depend on rounding. Remaining ties resolve by the algorithm's fixed scan
   order over records sorted by id, so the same input gives the same output
   on every run.
4. **Algorithm.** The exactly-`k` problem on `n` left and `m` right records
   becomes a square assignment of size `N = n + m - k`: `m - k` dummy rows
   and `n - k` dummy columns, cost 0 between a real and a dummy record, and
   a forbidden cost between two dummies and on pairs point 2 does not allow.
   The forbidden cost exceeds `N` times the largest allowed cost, so the
   optimum never uses it while the id pairing is available. The assignment
   is solved exactly by the Hungarian algorithm (shortest augmenting paths
   with potentials), `O(N³)` time and `O(N²)` memory, in pure Python with no
   new dependency and no kernel import. When `n = m = k` and every center is
   usable, the right centers are first shifted by the mean displacement;
   this changes every complete assignment's cost by the same amount, so the
   optimum is unchanged, and a rigidly moved group becomes coincident and
   is solved in `O(N²)`.
5. **Report.** Unchanged keys. A pass-two pair is listed under `changed`
   keyed by its left id with its differing fields (not `id`; `axis` up to
   sign), and in `renumbered` when its ids differ, as a pass-one pair is.
6. **Limits that remain.**
   - An added or removed feature combined with a move larger than about
     half the pitch, or larger than the gap between the added feature and
     the nearest old one: the shorter total move wins, so each old feature
     can be read as shifted onto its neighbour's new position, with the
     added feature at the other end of the pattern. Left x = 10, 30, 50;
     right adds x = 0 and moves the others by 30 to 40, 60, 80. Pass two
     pairs 10→0, 30→40, 50→60 (total 300) over 10→40, 30→60, 50→80 (total
     2700) and reports x = 80 as added. Pinned by a test.
   - A pattern moved by exactly a multiple of its pitch along the pattern:
     pass one pairs the coincident records first, so the report is one
     removed, one added, and the rest renumbered, as under ADR 0071. Pinned
     by a test.
   - A rotation of a part: displacement does not model it; the result is
     the least-displacement pairing, not the rotated correspondence.

## Options considered

- **Keep the id pass** (ADR 0071). Rejected; it mispairs the pinned case.
- **Greedy nearest-first on displacement.** Fast, but it breaks a rigid
  move larger than the pitch: left 0, 10, 20 and right 15, 25, 35 pairs
  10→15 and 20→25 first and is left with 0→35 (total 1275 against the
  identity's 675). That is the most frequent use of `cadx compare`.
  Rejected.
- **Exhaustive search over assignments.** Exact but factorial. Rejected.
- **`scipy.optimize.linear_sum_assignment`.** Exact and fast, but `scipy`
  is not a dependency and `compare` must stay import-light. Rejected.
- **Minimum-cardinality-free assignment** (pair as many records as shapes
  allow). Would pair a hole moved and renumbered with nothing else to
  explain it, and a removed hole with an unrelated added one, which ADR
  0071 reports as removed plus added (`test_hole_moved_and_renumbered_is_removed_plus_added`).
  Rejected; the id pass's count is the evidence that `k` features
  persisted.
- **Least variance of displacement** (the most uniform move). Would also
  solve the first limit in point 6, but the objective depends on the whole
  matching, so it is not a linear assignment; an exact solution needs an
  assignment per candidate translation. Rejected for cost.
- **Floating-point costs.** Ties in the symmetric case would depend on
  rounding, and the forbidden cost would swamp the precision of the real
  costs. Rejected for exact integers.

## Success criteria

- The pinned case reports the hole at x = 0 as added, three `changed`
  records with a 5 mm move, and `renumbered` mapping holes 1, 2, 3 to 2, 3,
  4.
- Whenever pass one pairs every record, the output is byte-identical to
  ADR 0071's.
- Every existing compare test is unchanged except the pinned case.
- A group moved rigidly with unchanged detection order (2, 5, and 50
  features; translations smaller and larger than the pitch) gives exactly
  the `changed` records the id pass gives, with `renumbered` empty.
- A widened plate keeps the id pass's result.
- Equal counts with one feature removed and another added elsewhere, the
  rest unmoved, still reports one removed and one added.
- A half-pitch tie resolves to the id pairing.
- A 500-feature group is compared in seconds, with the time measured.

## Failure criteria

- Any case where pass two reports more `added` plus `removed` records than
  the id pass.
- An existing compare key changes name or meaning.
- `cadx compare` imports the kernel or a new dependency.

## After Action Report

All success criteria are met except one rigid-move case the brief listed,
which pass one decides (below); no failure criterion was triggered.

- **Tests.** `tests/test_compare_displacement_pairing.py` adds 17
  kernel-free tests (30 cases with parametrisation), and the pinned test
  in `tests/test_compare_feature_pairing.py` was reversed and renamed
  `test_added_first_hole_with_the_others_moved_pairs_by_displacement`.
  Before the change 5 failed: the reversed test, a hole removed first with
  the others moved, two object groups each with an added-first hole, a
  200-hole plate with a hole added first and the rest moved, and the
  brute-force property test (60 random groups of up to 4 by 5 records,
  pairing compared with the exhaustive optimum). The other 26 cases are guards
  that pass on both versions: byte-identical output when pass one pairs
  every record (the expected string was generated by the ADR 0071 code),
  rigid moves of 2, 5, and 50 features (0.5, diagonal 5, 1.3 and 2.7
  pitches, and one pitch across a row) with `renumbered` empty, a
  200-hole plate moved by 2.7 pitches, a widened plate, one removed and
  another added, shapes, resized holes, unusable centers, the half-pitch
  tie, determinism across input order and three hash seeds, and the two
  limits of point 6. The property test also asserts that `added` plus
  `removed` equals the id pass's count in every case.
- **One brief case not met: a rigid move of exactly one pitch along the
  pattern.** Pass one pairs the n - 1 features that land on each other's
  old positions, so the report is one removed, one added, and the rest
  renumbered, as under ADR 0071 (pinned by
  `test_limit_row_moved_by_exactly_one_pitch_is_paired_by_pass_one`).
  Changing it means changing pass one, which the brief requires to stay
  byte-identical when it pairs everything. One pitch across a row (no
  coincidence) is covered by the rigid-move test. The same effect appears
  on a widened 25 x 20 plate scaled by 1.1 in x: the holes that land on
  another hole's old position are paired by pass one (40 removed, 40
  added), identically before and after this ADR.
- **Real runs** (`cadx run` on designs written in a temporary directory;
  `cadx compare` with the ADR 0071 code, then this ADR's):
  - Plate, holes at x = -20, 0, 20, then -35, -15, 5, 25 (a hole added
    first and the rest moved by 5 mm). Before: added `plate_hole_4` (x =
    25); holes 1 to 3 `changed` to -35, -15, 5; `renumbered` empty. After:
    added `plate_hole_1` (x = -35); holes 1, 2, 3 `changed` to -15, 5, 25
    and `renumbered` to 2, 3, 4. Both: 1 added, 5 changed (two planar
    faces), 0 removed.
  - Two-part assembly, bracket placement x = 0 then 7. Before and after
    identical: 0 added, 0 removed, both bracket holes and 6 faces
    `changed` by 7 mm, `renumbered` empty.
  - The same assembly, bracket holes x = -10, 10 then -16, -8, 12 (a hole
    added first, the others moved by 2 mm). Before: added `bracket_hole_3`
    (x = 12); holes 1, 2 `changed` to -16 and -8. After: added
    `bracket_hole_1` (x = -16); holes 1, 2 `changed` to -8 and 12 and
    `renumbered` to 2, 3. Both: 1 added, 4 changed.
  - Perforated plate, 20 x 10 holes at 8 mm pitch, placement moved by
    (11.3, 2.1), 1.4 pitches. Before and after identical: 200 holes and 6
    faces `changed`, `renumbered` empty, nothing added or removed;
    `cadx compare` 1.0 s before, 0.9 s after.
- **500-feature group** (one group of 25 x 20 hand-written holes, pass
  two timed alone): rigid move of 0.5 mm 0.68 s and of 2.7 pitches
  0.74 s (both centered); plate widened by 1.4 in x 3.1 s; a hole added
  first and the rest moved by 2 mm 0.63 s, or by 1.3 pitches 2.2 s;
  unrelated random scatter 1.5 s. Building the integer cost matrix is
  about 0.6 s of each. Pass one (ADR 0071, unchanged) takes 3.4 to 5 s on
  the same groups, so it now dominates. The 1.3-pitch case also shows the
  first limit of point 6: 475 of the 500 holes renumber instead of all
  500, because in the row holding the added hole each hole shifts onto its
  neighbour's new position.
- **Gate.** Fast suite 786 passed, 22 skipped; every `tests/test_compare*.py`
  including the `kernel` tests 109 passed; `ruff check src tests` and
  `python3 -m mypy` clean.

## Addendum (2026-12-01, coordinator): size limit

Measured after merge, pass two alone on one group of hand-written holes:
1.5 s at 400 features, 24.6 s at 1,024 (plate widened by 1.37), and 196 s at
2,025. The id pass it replaced was linear. A cubic cost with no bound is not
acceptable in a command an agent calls between edits, so
`compare.ASSIGNMENT_SIZE_LIMIT = 500` bounds the assignment: a group whose
square problem would have more than 500 rows (`n + m - k`) is paired by id,
which is the ADR 0071 rule. That rule gives the same result as the
assignment whenever detection order did not change (the hard constraints
above), so only the renumber-and-move case on a group of more than about 500
leftover features keeps the ADR 0071 mispairing. A faster solver or a
spatial index would lift the limit; neither is done here. Pinned by
`test_group_over_the_size_limit_falls_back_to_the_id_pairing`, which lowers
the limit to 6. (The limit is 2,500 since the addendum on pairing cost
below.)

## Addendum (2026-12-02): pairing cost

Both passes are now near the cost of the problem rather than of every pair,
and the size limit above is raised from 500 to 2,500 rows. Output is
unchanged below the old limit.

- **Pass one (ADR 0071).** `_geometric_candidates` indexes the right
  records in a hash grid keyed by `(kind, source_object, locating
  signature)`, a magnitude class (the largest index component in
  `[2**(e-1), 2**e)`), and a cell sized from the relative tolerance of that
  class. Each left record looks in its own class and the two adjacent ones,
  in the 3**d cells around its point (the first three locating components,
  an axis by absolute value). `_pair_distance` still decides each pair, so
  the candidate set is the full scan's: `tests/test_compare_pass_one_index.py`
  compares the two on 150 random input sets and on adversarial ones (values
  on cell boundaries and powers of two, pairs exactly at the tolerance bound,
  magnitudes from 2**-22 to 2**59, coincident records, records without a
  center, malformed and non-finite facts). Mutating the cell size or the
  adjacent-class lookup fails 22 to 129 of its 255 cases.
- **Pass two.** `_SparseAssignment` solves the problem of points 1 to 4 as
  the same square assignment with the dummy rows merged into one supply
  node and the dummy columns into one capacity node, by shortest augmenting
  paths with potentials over candidate pairs: the same-id pair, the 20
  nearest allowed records, and the 6 allowed records nearest the same-id
  partner (centers shifted by the mean displacement when every record is
  paired, as in point 4). Pricing then checks every allowed pair outside
  the candidates against the potentials with a k-d tree and adds any whose
  reduced cost is not positive; when none is left the potentials prove the
  result optimal over all pairs. The optimum is the only one exactly when
  the residual graph has no cycle of zero reduced cost. When it is the only
  one, every exact solver returns it, so the dense solver's output is
  unchanged. When it is not, a group of up to 500 rows (`DENSE_SIZE_LIMIT`)
  is solved again by the dense solver, whose scan order has always broken
  those ties; a larger group keeps the sparse solver's choice, which is
  also an exact optimum under point 3. A solution that needs more than 12
  million units of work (arcs relaxed and tree nodes visited, about 5 s on
  fjord) is abandoned: the dense solver decides a group of up to 500 rows
  and a larger one pairs by id. The work count, not the clock, keeps the
  result independent of the machine.
- **Size limit.** `ASSIGNMENT_SIZE_LIMIT` is 2,500, the largest size at
  which the worst of the five cases below stays under 5 s (widened plate:
  4.1 s at 2,464 features, 5.6 s at 2,989, 8.3 s at 3,976).

Measurements on fjord (other agents running), one group of hand-written
holes at 10 mm pitch, left and right of equal size except the added hole.
"Before" is the code at the start of this work (ADR 0080 with the 500-row
limit); pass two "before" at 2,000 and 8,000 is the id fallback.

| Features | Case | Pass one before | Pass one after | Pass two before | Pass two after | `compare_runs` before | after |
|---|---|---|---|---|---|---|---|
| 500 | rigid move (27.3, 3.1) | 4.4 s | 0.04 s | 0.7 s | 0.17 s | 4.7 s | 0.21 s |
| 500 | widened (x * 1.37) | 3.8 s | 0.04 s | 3.0 s | 0.31 s | 7.1 s | 0.36 s |
| 500 | hole added first, 2 mm move | 3.9 s | 0.03 s | 0.56 s * | 0.14 s | 3.9 s | 0.19 s |
| 500 | hole added first, 1.3-pitch move | 3.9 s | 0.04 s | 2.0 s * | 0.24 s | 4.2 s | 0.31 s |
| 500 | random scatter | 4.2 s | 0.04 s | 1.4 s | 0.23 s | 5.6 s | 0.28 s |
| 2,000 | rigid move | 85 s | 0.17 s | id | 0.69 s | 62 s | 0.91 s |
| 2,000 | widened | 60 s | 0.17 s | id | 2.7 s | 66 s | 2.9 s |
| 2,000 | added, 2 mm | 63 s | 0.14 s | id | 0.63 s | 61 s | 0.84 s |
| 2,000 | added, 1.3 pitch | 60 s | 0.18 s | id | 1.5 s | 62 s | 1.6 s |
| 2,000 | random scatter | 62 s | 0.14 s | id | 2.0 s | 61 s | 2.2 s |
| 8,000 | rigid move | 956 s | 0.70 s | id | 3.3 s † | not run | 0.96 s |
| 8,000 | widened | not run | 0.71 s | id | 24 s † | not run | 0.95 s |
| 8,000 | added, 2 mm | not run | 0.58 s | id | 3.0 s † | not run | 0.84 s |
| 8,000 | added, 1.3 pitch | not run | 0.57 s | id | 11 s † | not run | 0.85 s |
| 8,000 | random scatter | not run | 0.58 s | id | 21 s † | not run | 0.83 s |

\* 501 rows, over the old limit: the default code paired these by id in
0.00 s; the times shown are the dense solver with the limit lifted. The
coordinator's addendum above has the dense solver at 24.6 s for 1,024
features and 196 s for 2,025. † With the size limit lifted; under the new
limit an 8,000-feature group pairs by id, and `compare_runs` takes the time
in the last column.

Growth: pass one is linear (0.04 s, 0.17 s, 0.70 s for 500, 2,000, 8,000).
Pass two is between linear and quadratic: the rigid and added-2 mm cases
grow about 4.5 times per factor of four, the widened plate and scatter
about 8 to 10 times, because their augmenting paths lengthen with the
group. Results with the limit lifted match the dense solver's where both
ran (475 of 500 renumbered in the 1.3-pitch case, as in the After Action
Report).

Correctness: a corpus of 400 seeded synthetic pairs of `spatial.json`
files (groups of 1 to 60 features of five kinds on one to three objects,
with moves, a widened plate, resizes, additions, removals, renumberings,
exact duplicates, axis flips, values jittered within and just beyond the
tolerance, missing centers, magnitudes from 0 to 1e7) produced
byte-identical `compare_runs` output before and after each step.
`tests/test_compare_sparse_assignment.py` checks the sparse solver's
optimum and its uniqueness verdict against exhaustive search on 750 small
random groups (with the candidates cut to the same-id pairs, so that
pricing must find every other pair), its optimum against the dense solver
on up to 120 groups of up to 30 records a side, and the fallbacks. The
brute-force property test above passes unchanged, and
`test_600_hole_group_with_a_hole_added_first_pairs_by_displacement` pins a
group over the old limit that is now paired by displacement.
