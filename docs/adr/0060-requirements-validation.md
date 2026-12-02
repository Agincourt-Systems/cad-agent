# ADR 0060 — Validate requirement checks against a per-type key table

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-11-24 code review, proposal 1

## Motivation

`cadx evaluate` ignores any key a check does not read. The 2026-11-24 fix made
`dimension`, `topology`, and `clearance` fail when none of `equals`/`min`/`max`
is present, so `equal: 80` no longer passes there. Every other misspelling is
still silent: `method: exakt` on a `clearance` quietly uses the AABB method,
`occluder:` on a `view_cone` drops the occlusion test, `tolerence:` uses
tolerance 0, and `severity: warning` on a DFM rule is read as `fail`. The guards
that do exist are scattered through the `_check_*` functions, one per incident.
The harness is a gate for autonomous agents, so an ignored key is a requirement
that was never checked.

## Decision

1. **One table.** `evaluate._CHECK_SCHEMAS` maps each implemented check `type`
   to its required keys, its optional keys, an optional "at least one of" group,
   and a value kind for each key. It was built by reading every `check[...]`
   and `check.get(...)` in `evaluate.py` and `dfm.evaluate_manufacturability`
   (including the keys ADR 0059 adds). The value kinds are cheap and closed:
   number (not a boolean), string, boolean, list, mapping, a list of exactly
   two items, an enumeration, or "any". A kind marked nullable also accepts
   `null` where the evaluator already treats `null` as absent.
2. **Nested entries.** Three nested shapes are validated with their own key
   tables: feature selectors (`selector` of `feature_count`/`feature_dimension`
   and each entry of `feature_alignment.features`: `id`, `kind`,
   `source_object`), `center_of_mass.region` (`min`, `max`), and each
   `manufacturability` rule entry (`rule` required; `min`, `factor`,
   `severity`; `blank_length` only on `min_flange`, the one rule that reads it).
   A rule entry whose `rule` is not a known rule keeps its existing handling in
   `dfm.py` (the check fails naming it while the known rules still run), so its
   keys are not judged. Each parameter set of a `parametric` check must be a
   mapping; its keys are design parameters and are not judged.
3. **Where it runs.** `_evaluate_check`, the existing per-check boundary,
   validates after the `id`/`type` guard and before dispatch. A check with an
   unknown key, a missing required key, a wrong value kind, or none of its
   "at least one of" keys fails alone with `status: "fail"` and an `error`. The
   error names each problem, suggests the closest allowed key for a near miss
   (`difflib`, cutoff 0.6), and lists the allowed keys. It never aborts
   `cadx evaluate`.
4. **Unknown types still raise.** A `type` missing from the table (including
   the unimplemented `symmetry` and `visual`) skips validation and reaches
   `_dispatch_check`, which raises `UnsupportedCheckType` (ADR 0020).
   *Superseded by ADR 0078: an unknown type is an invalid entry that fails
   alone, and `UnsupportedCheckType` no longer exists.*
5. **Parametric sub-checks.** A `parametric` check validates every sub-check
   with the same table before it deletes the old sweep directory or runs any
   set. An invalid sub-check fails the parametric check alone, with an error
   that names the sub-check; no set runs. A sub-check of an unknown type raises
   `UnsupportedCheckType`, as it would when the first set evaluated it.
6. **Annotation keys.** `description` and `note` are allowed on every check
   type and in every nested entry that has a key table. No file in the repo
   uses them today; they are allowed because they are free text that cannot
   be mistaken for a requirement, and an agent-written requirements file that
   carries them was accepted before this ADR and must not start failing.
7. **Guards removed.** The table makes these guards redundant, so they are
   removed: `_missing_expectation_error` and its five call sites (replaced by
   the "at least one of" group for `dimension`, `topology`, `clearance`,
   `feature_count`, `feature_dimension`); the unsupported-`frame` branch of
   `_part_frame_target` (an enumeration); and the missing-`axis`,
   missing-`half_angle_deg`, and missing-`apex` guards of `_check_view_cone`.
   Guards the table cannot express stay: the `id`/`type` guard, `frame: part`
   on a target without `bbox`, `min_tip_angle_deg` without a positive
   `com_height`, a `view_cone` with an empty `targets` list, axis shape and
   half-angle range, reference resolution, and the unknown DFM rule name.
8. **Requirements-file top level** (`units`, `checks`) is out of scope.

## Options considered

- **Validate the whole file before evaluating anything** (the proposal's
  wording). Rejected: one bad check would then block every good check, which
  breaks the ADR 0021/0022 contract that a malformed check fails alone.
- **JSON Schema** (`jsonschema` package). Rejected: a new dependency, and its
  errors do not name the check or suggest the intended key.
- **Per-function guards, extended.** Rejected: that is the current pattern,
  and it is why each incident fixed only one instance.
- **Validate parametric sub-checks only per set.** Rejected: a typo would then
  cost one design run per set and be reported once per set.

## Success and failure criteria

Success:

- `equal: 80`, `tolerence: 0.1`, `method: exakt`, `occluder: [...]`, and
  `severity: warning` each fail their check with an error naming the key and a
  suggestion; the neighbouring checks still evaluate.
- A malformed parametric sub-check fails the parametric check before any set
  runs, and the earlier sweep directory is kept.
- An unknown `type` still raises `ValueError`.
- No requirement file used by an existing test, no example in README or
  `docs/`, the `cadx init` starter, and no key documented in README gains a
  failure (verified by extracting every check from those sources and
  validating it).
- `test_evaluator_robustness.py` and `test_graceful_evaluation.py` pass with
  unchanged assertions.

Failure: any existing test needs a weaker assertion; any documented key is
rejected; validation raises for a known type.

## After Action Report

All success criteria are met. `tests/test_requirements_validation.py` has 46
tests. The first 37 were written before the validator: with a stub that
accepted everything, 27 failed and 10 passed (the 10 pin that valid checks,
annotations, nullable values, and unknown DFM rule names are not rejected, and
that unknown types raise). Nine more cases were added after the
implementation to cover the remaining validator branches.

- The typos named in the criteria each fail their check with the key named
  and a suggestion; the neighbouring check passes.
- A malformed parametric sub-check fails the parametric check before any set
  runs, and the earlier `sweeps/<id>/` directory survives.
- An unknown `type`, including `symmetry` and `visual`, still raises.
- An extraction script validated 172 checks found in `tests/`, `src/`,
  README, and `docs/`. It rejected 26. Each one is a deliberately invalid test
  input, a check-result record rather than a requirement (`test_publish.py`),
  an f-string fragment the extractor could not render
  (`test_rom_enforcement.py`; the real file validates and its tests pass), or
  one aspirational example in `docs/specs/agentic-cad-harness-spec.md`: a
  `manufacturability` check with top-level `rule: min_wall_thickness`. That
  rule does not exist, and the same example file uses the unimplemented type
  `assembly_clearance`, which already raises, so the file never evaluated.
  The check used to pass vacuously and now fails naming `rule`.
  `test_readme_and_starter_examples_validate` pins the README and the
  `cadx init` starter.
- `test_evaluator_robustness.py`, `test_graceful_evaluation.py`,
  `test_view_cone.py` (missing `axis`), and `test_part_frame_dimensions.py`
  (unknown `frame`) pass with unchanged assertions; their messages now come
  from the validator.

The removed guards are listed in decision 7. The non-numeric `half_angle_deg`
branch of `_check_view_cone` was also removed, because the table types the key
as a number.

### Addendum before merge: checks that assert nothing

The AAR above left two fail-open cases: a `bend` check with no clause and a
`manufacturability` check with no `rules` both passed. The table now closes
them and two siblings. `bend` needs at least one of `count`, `angle`,
`inside_radius`, `direction`. `manufacturability.rules` is required. The lists
`manufacturability.rules`, `parametric.params`, and `view_cone.targets` must
not be empty (`_Schema.nonempty`). Eight tests in
`tests/test_requirements_validation.py` cover these; all eight failed before
the change. No existing test or documented example used any of these forms.
