# ADR 0070 — Parametric sets overlay nested parameters key by key

- **Status:** accepted
- **Date:** 2026-12-01
- **Source:** LOG.md 2026-12-01, "Found by the agents, out of scope, not
  fixed", proposal 7
- **Amends:** ADR 0058 decision 1 (the overlay was shallow)

## Motivation

ADR 0058 runs each `parametric` set with `{**run_params, **set}`, so a
parameter the set does not name keeps the run's value. The overlay is
shallow. A run executed with

```yaml
motor: {kv: 900, poles: 14}
```

and swept with the set `{motor: {kv: 1200}}` runs the design with
`motor: {kv: 1200}`. `poles` is gone, and a design that reads
`params["motor"].get("poles", 12)` evaluates its default, not the run's 14.
That is the silent-default defect ADR 0058 fixed, one level down. ADR 0058
rejected a deep merge because "parameters in this project are flat scalars in
every example"; a design that groups parameters by component is ordinary
YAML, and the shallow rule punishes it without a warning.

## Decision

1. **Recursive overlay for mappings.** The parameters of a set are
   `overlay(run_params, set)`: for each key of the set, if both the run value
   and the set value are mappings, the result is `overlay(run_value,
   set_value)`, to any depth; otherwise the set's value replaces the run's
   value whole. Keys the set does not name keep the run's value. Lists,
   scalars, and `null` are replaced whole, and so is a value whose type
   differs between run and set (a mapping replaced by a scalar, or a scalar
   by a mapping).
2. **Lists are not merged.** A list of parameters has no key to match
   elements by, and merging by position would make "a shorter list" impossible
   to state. A set that names a list states the whole list.
3. **The overlay never mutates the run's parameters.** `base_params` is
   shared by every set and is recorded as-is; a set's override must not leak
   into the next set or into the record.
4. **Record unchanged.** `base_params` stays the run's parameters, and each
   set's `params` stays the set as written in `requirements.yaml` (ADR 0058
   decision 4). No key is added: the parameters a set ran with follow from
   `base_params`, the set, and the rule in decision 1, and they are also on
   disk in that set's `sweeps/<id>/NNNN/params.resolved.yaml`, which the
   worker reads. A reader can tell what ran without a new key.
5. **A set cannot remove a key.** A set can change any value at any depth,
   but cannot delete a key the run defines, inside a mapping or at the top
   level (ADR 0058 already had this property at the top level). Writing
   `null` passes `None` to the design; it does not remove the key. This is
   acceptable: removing a parameter makes the design fall back to its own
   default, which is the silent default this overlay exists to prevent. A
   sweep that needs a different value states it. A study that needs a
   different parameter structure is a different run (`cadx run` with its own
   params file), not a set.
6. **One code path.** The overlay lives in `evaluate._overlay_params`, called
   from `_check_parametric`, which `cadx evaluate` and `cadx sweep` both reach
   (ADR 0058 decision 3). A run directory without a parameter record
   (`base_params: null`) overlays the set on an empty mapping, as before.

## Options considered

- **Keep the shallow overlay and document it.** Rejected: the set
  `{motor: {kv: 1200}}` reads as "change kv", and silently dropping `poles`
  is the defect ADR 0058 exists to prevent.
- **Opt-in deep merge (`merge: deep` on the check).** Rejected: the default
  would remain the surprising behavior.
- **Merge lists by index.** Rejected (decision 2).
- **A deletion marker (for example `!delete`).** Rejected: no example needs
  it, and removing a parameter reintroduces the design default (decision 5).
- **Record the effective parameters in each set record.** Rejected for now
  (decision 4): derivable, already on disk, and it would double the size of
  each set record for large parameter files.

## Success and failure criteria

Success:

- A run with `motor: {kv: 900, poles: 14}` swept with `{motor: {kv: 1200}}`
  runs the design with `kv` 1200 and `poles` 14, through `cadx evaluate` and
  `cadx sweep`.
- The merge reaches any depth; lists, scalars, `null`, and type mismatches
  are replaced whole.
- A second set does not see the first set's override; `base_params` in the
  record equals the run's parameters.
- Every existing parametric test passes unchanged.

Failure:

- An existing parametric test needs a changed assertion.
- A flat (scalar-only) parameter set gives a different result than before.
