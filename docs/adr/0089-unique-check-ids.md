# ADR 0089 — A requirements file needs unique check ids

- **Status:** accepted
- **Date:** 2026-12-03
- **Source:** LOG.md, 2026-12-02, "The 16 follow-up findings implemented
  (ADRs 0083–0085)", finding 4

## Motivation

A check's `id` is how every consumer names it: the `failed` list of `cadx
evaluate`, `report.md`, the sweep directory `sweeps/<check id>/` of a
`parametric` check, and `cadx compare`, which keys check statuses by id.
`requirements.validate_check` only requires that the key exists, so a file
with

```yaml
checks:
  - {id: width, type: dimension, target: obj.plate.bbox.size.x, equals: 80}
  - {id: width, type: dimension, target: obj.plate.bbox.size.y, equals: 20}
```

evaluates both, writes two records with the id `width` to `checks.json`, and
lists `width` twice in `failed`. Three things then go wrong.

- `cadx compare` rejects that `checks.json` ("repeats the id", LOG
  2026-12-02, D14), so a run that `cadx evaluate` accepted cannot be
  compared.
- Two `parametric` checks with one id write their sweeps into one directory;
  the second clears the first's.
- A reader of `failed: ["width"]` cannot tell which requirement failed.

The same seam exists for the id's type. `compare` reads a string or an
integer id (YAML `id: 7`) and rejects any other, while `evaluate` writes an
`id` of `null`, `true`, `7.5`, or a list as given.

## Decision

1. **An id is a string or an integer.** `requirements.load_checks` rejects a
   check whose `id` is anything else (`null`, a boolean, a float, a list, a
   mapping). An integer id is the same id as its decimal string, as
   `compare` reads it, so `7` and `"7"` are one id.
2. **Ids are unique in the file.** `load_checks` rejects a file in which two
   entries of `checks` have the same id.
3. **Both are file errors.** `load_checks` raises `RequirementsFileError`
   naming the file and every such entry by position, for example
   `requirements file req.yaml: checks[1] repeats the id 'width' of
   checks[0]` and `checks[2] has an id that is not a string or an integer:
   7.5`. `cadx evaluate`, `cadx sweep`, and `cadx loop` all load the file
   through this function, so each exits 1 with the JSON error before
   anything is evaluated or run, and no `checks.json` is written. A
   duplicate is a property of the file, not of one entry: neither entry is
   the wrong one, so failing one of them alone (the ADR 0078 rule for a bad
   entry) would report the other as if it were sound.
4. **Entries without an id are unchanged.** An entry that is not a mapping,
   or has no `id` key, still fails alone under the fallback id
   `check[<position>]` (ADR 0060); it has no id to repeat.
5. **Sub-checks are unchanged.** The ids of a `parametric` check's
   sub-checks are local to it and are not read by `compare`; they are not
   judged here.

## Options considered

- **Fail the later duplicate alone.** Keeps the other checks' results, and
  leaves `checks.json` with two records of one id unless the record's id is
  rewritten, which would report an id the author never wrote. Rejected.
- **Let `compare` accept duplicates.** One status would hide the other
  (D14). Rejected there for that reason.
- **Uniqueness only, no type rule.** Leaves `evaluate` writing ids that
  `compare` rejects, the same seam by another route. Rejected.

## Success criteria

- `cadx evaluate`, `cadx sweep`, and `cadx loop` on a file with a repeated
  id exit 1 with a JSON error naming the file, the id, and both positions;
  `evaluate` writes no `checks.json`, and `loop` creates no run directory.
- `id: 7` and `id: "7"` in one file are a repeat.
- An `id` of `null`, `true`, `7.5`, a list, or a mapping is rejected by
  position.
- A file with unique string and integer ids evaluates as before, and the
  `checks.json` it writes is accepted by `cadx compare`.
- An entry with no `id` still fails alone.

## Failure criteria

- A file whose ids are unique strings or integers is rejected.
- Any change in the record of a check in an accepted file.

## After Action Report

All success criteria are met; no failure criterion was triggered.

- **Tests.** `tests/test_unique_check_ids.py` adds 20 tests, none of which
  needs the kernel. Against the code before the change 13 failed. The 7
  that passed pin what must not change: unique string and integer ids load
  as written (a negative integer and an empty string included), the four
  kinds of entry without an id are left to fail alone, sub-check ids are not
  judged, and a file that `evaluate` accepts gives a `checks.json` that
  `compare` accepts.
- **What the user sees.** `cadx evaluate` on the motivating file exits 1
  with `requirements file PATH: checks[1] repeats the id 'width' of
  checks[0]`, an empty stderr, and no `checks.json` (an earlier one is
  deleted, ADR 0078). `cadx sweep` exits 1 before it creates `sweeps/`, and
  `cadx loop` exits 1 before it creates a run directory. Before, `evaluate`
  exited 1 only because a check failed, listed `width` twice in `failed`,
  and wrote a `checks.json` that `compare` refused.
- **Existing tests.** No assertion changed: no requirements file in the
  suite repeats an id or uses an id that is not a string or an integer.
  Fast suite: 1830 passed, 27 skipped.
- **Files outside `requirements.py`.** None in `src/`.
- **Left open.** The fallback id `check[<position>]` of an entry without an
  id can equal an id another entry states; that is recorded as a proposal
  in `LOG.md`. Two different ids can still map to one sweep directory name,
  which `parametric.sweep_dir_name` documents as accepted.
