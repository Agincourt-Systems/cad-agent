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
   - A move larger than about half the pitch combined with an added or
     removed feature: the shorter total move wins. Left x = 10, 30, 50;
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
