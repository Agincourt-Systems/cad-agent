"""Requirements-file loading and per-check key validation (ADRs 0060, 0069).

:func:`load_checks` judges a file's top level; :func:`validate_check` judges
one check entry against its key table before the evaluator dispatches it.
"""

from __future__ import annotations

import difflib
from math import isfinite
from pathlib import Path
from typing import Any, cast

from cadx.dfm import RULES
from cadx.files import RequirementsFileError, find_non_finite, load_requirements


# --- Requirement validation (ADR 0060) ---------------------------------------
#
# A value kind is one of the strings in ``_KIND_NAMES`` or ``"any"``, a tuple
# of allowed literal values (an enumeration), or a nested ``_Schema`` for a
# mapping. A trailing ``?`` also accepts ``null``; it is used only where the
# evaluator already reads ``null`` as "absent". Every number must be finite
# (ADR 0084): a ``number`` value is judged by its kind, and the kinds that do
# not type their contents (``_UNTYPED_KINDS``) are searched to any depth.

_KIND_NAMES = {
    "number": "a number",
    "string": "a string",
    "bool": "true or false",
    "list": "a list",
    "pair": "a list of two items",
    "mapping": "a mapping",
}
_UNTYPED_KINDS = ("any", "list", "pair", "mapping")


class _Schema:
    """Key table for one check type or one nested mapping (ADR 0060).

    ``required`` and ``optional`` map each key to its value kind. ``one_of``
    names keys of which at least one must be present. ``items`` maps a
    list-valued key to the kind of each of its entries. ``min_items`` maps a
    list-valued key to the fewest entries with which the check still asserts
    something (ADR 0078). ``unwalked`` names keys whose untyped value is not
    searched for non-finite numbers (ADR 0084), because nothing reads it or
    it is judged elsewhere.
    """

    def __init__(
        self,
        required: dict[str, Any] | None = None,
        optional: dict[str, Any] | None = None,
        one_of: tuple[str, ...] = (),
        items: dict[str, Any] | None = None,
        min_items: dict[str, int] | None = None,
        unwalked: tuple[str, ...] = (),
    ) -> None:
        self.required = required or {}
        # Free-text annotations are accepted everywhere (ADR 0060 decision 6).
        self.optional = {**(optional or {}), "description": "any", "note": "any"}
        self.one_of = one_of
        self.items = items or {}
        self.min_items = min_items or {}
        # The annotations are never read or echoed into a record.
        self.unwalked = {"description", "note", *unwalked}

    @property
    def allowed(self) -> list[str]:
        return sorted({*self.required, *self.optional})


_NUMERIC_CLAUSES = {"equals": "number", "min": "number", "max": "number", "tolerance": "number"}
_EXPECTATION = ("equals", "min", "max")
_SELECTOR = _Schema(optional={"id": "string", "kind": "string", "source_object": "string"})
_RULE_BASE = {"min": "number?", "factor": "number", "severity": ("fail", "warn")}
# Rule-specific keys: dfm reads ``rule["blank_length"]`` only in min_flange.
_RULE_EXTRA = {"min_flange": {"blank_length": "number?"}}
# Item kinds with their own validators in ``_item_problems``.
_SUB_CHECK = "sub-check"
_DFM_RULE = "dfm-rule"

_CHECK_SCHEMAS: dict[str, _Schema] = {
    "dimension": _Schema(
        required={"target": "string"},
        optional={**_NUMERIC_CLAUSES, "frame": ("world", "part")},
        one_of=_EXPECTATION,
    ),
    "topology": _Schema(
        required={"target": "string"},
        optional={**_NUMERIC_CLAUSES, "frame": ("world", "part")},
        one_of=_EXPECTATION,
    ),
    "clearance": _Schema(
        required={"between": "pair"},
        optional={**_NUMERIC_CLAUSES, "method": ("aabb", "exact")},
        one_of=_EXPECTATION,
    ),
    "feature_count": _Schema(
        optional={**_NUMERIC_CLAUSES, "kind": "string", "selector": _SELECTOR},
        one_of=_EXPECTATION,
    ),
    "feature_dimension": _Schema(
        required={"property": "string"},
        optional={**_NUMERIC_CLAUSES, "kind": "string", "selector": _SELECTOR},
        one_of=_EXPECTATION,
    ),
    "feature_alignment": _Schema(
        required={"features": "pair"},
        optional={"tolerance": "number", "diameter_tolerance": "number"},
        items={"features": _SELECTOR},
    ),
    # Fewer than two objects leave no pair to measure (ADR 0078).
    "interference": _Schema(optional={"between": "list", "tolerance": "number"}, min_items={"between": 2}),
    "center_of_mass": _Schema(
        optional={
            "target": "string",
            "expected": "list",
            "region": _Schema(required={"min": "list", "max": "list"}),
            "tolerance": "number",
        },
        one_of=("expected", "region"),
    ),
    "stability": _Schema(
        required={"support": "list"},
        optional={
            "target": "string",
            "min_margin": "number",
            "com_height": "number?",
            "min_tip_angle_deg": "number",
        },
    ),
    "view_cone": _Schema(
        required={"apex": "any", "axis": "list", "half_angle_deg": "number", "targets": "list"},
        optional={"occluders": "list?"},
        min_items={"targets": 1},
    ),
    "bend": _Schema(
        optional={
            "count": "number",
            "angle": "number",
            "inside_radius": "number",
            "direction": ("up", "down"),
            "tolerance": "number",
            "object": "string",
        },
        # Without a clause the check compares nothing and would pass.
        one_of=("count", "angle", "inside_radius", "direction"),
    ),
    "manufacturability": _Schema(
        required={"rules": "list"},
        optional={
            "thickness": "number?",
            "material": "any",
            "object": "string",
            "kind": "string",
            "exclude_detected": "bool",
            # dfm treats any value but "flat" as the folded (bbox) frame;
            # "folded" names that default so it can be written explicitly.
            "frame": ("flat", "folded"),
            "blank_length": "number?",
            "blank_width": "number?",
        },
        items={"rules": _DFM_RULE},
        min_items={"rules": 1},
    ),
    # Without sub-checks every set whose run succeeds would pass (ADR 0078).
    "parametric": _Schema(
        required={"params": "list", "checks": "list"},
        optional={"fail_on_range_violation": "bool"},
        items={"params": "mapping", "checks": _SUB_CHECK},
        min_items={"params": 1, "checks": 1},
    ),
}

# Top-level keys of a requirements file (ADR 0069). Only ``checks`` is read;
# ``intent`` and ``assumptions`` are documented in the design spec and are not
# interpreted. Every comparison is in millimeters with no conversion, so a file
# that states another unit would be judged in the wrong one.
_REQUIREMENTS_SCHEMA = _Schema(
    optional={"checks": "list?", "units": ("mm",), "intent": "any", "assumptions": "any"},
    # Each check is judged alone by validate_check, so that one bad number
    # fails one check, not the file.
    unwalked=("checks", "intent", "assumptions"),
)

# The routed check types, in the order the unknown-type error lists them.
KNOWN_CHECK_TYPES = tuple(sorted(_CHECK_SCHEMAS))
# Named by the design specification but not implemented; reported as such.
_UNIMPLEMENTED_TYPES = ("symmetry", "visual")


def _kind_problem(name: str, value: Any, kind: Any) -> str | None:
    """Return why ``value`` does not match ``kind``, or ``None`` if it does."""

    if isinstance(kind, str) and kind.endswith("?"):
        if value is None:
            return None
        kind = kind[:-1]
    if kind == "any":
        return None
    if isinstance(kind, tuple):
        if value in kind:
            return None
        return f"{name} must be one of {', '.join(repr(option) for option in kind)}; got {value!r}"
    if isinstance(kind, _Schema):
        kind = "mapping"
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "number" and is_number and not isfinite(value):
        return _non_finite_message(name, value)
    ok = {
        "number": is_number,
        "string": isinstance(value, str),
        "bool": isinstance(value, bool),
        "list": isinstance(value, list),
        "pair": isinstance(value, list) and len(value) == 2,
        "mapping": isinstance(value, dict),
    }[kind]
    return None if ok else f"{name} must be {_KIND_NAMES[kind]}; got {value!r}"


def _non_finite_message(name: str, value: float) -> str:
    return f"{name} must be a finite number; got {value!r}"


def _untyped_problem(name: str, value: Any, kind: Any) -> str | None:
    """Return the first non-finite number in an untyped ``value`` (ADR 0084).

    An infinite bound or tolerance makes a comparison pass vacuously, NaN
    makes every comparison false, and either one echoed into ``checks.json``
    is not JSON. ``name`` starts the location: ``key 'support'[2][0]``.
    """

    if not (isinstance(kind, str) and kind.rstrip("?") in _UNTYPED_KINDS):
        return None
    found = find_non_finite(value, name)
    return None if found is None else _non_finite_message(*found)


def _schema_problems(entry: dict[str, Any], schema: _Schema, label: str) -> list[str]:
    """Validate one mapping against ``schema``; return every problem found.

    ``label`` names the mapping in the allowed-keys message (``"dimension"``,
    ``"selector"``).
    """

    problems: list[str] = []
    allowed = schema.allowed
    key_problem = False
    for key in entry:
        if key not in schema.required and key not in schema.optional:
            key_problem = True
            close = difflib.get_close_matches(str(key), allowed, n=1, cutoff=0.6)
            hint = f" (did you mean {close[0]!r}?)" if close else ""
            problems.append(f"unknown key {key!r}{hint}")
    for key in schema.required:
        if key not in entry:
            key_problem = True
            problems.append(f"missing required key {key!r}")
    if schema.one_of and not any(key in entry for key in schema.one_of):
        problems.append(
            f"check declares none of {', '.join(repr(key) for key in schema.one_of)}; there is nothing to compare"
        )
    for key, kind in {**schema.required, **schema.optional}.items():
        if key not in entry:
            continue
        problem = _kind_problem(f"key {key!r}", entry[key], kind)
        if problem is not None:
            problems.append(problem)
            continue
        if isinstance(kind, _Schema):
            problems.extend(f"{key}: {nested}" for nested in _schema_problems(entry[key], kind, key))
        elif key not in schema.items and key not in schema.unwalked:
            untyped = _untyped_problem(f"key {key!r}", entry[key], kind)
            if untyped is not None:
                problems.append(untyped)
        # The kind check above guarantees a min_items key holds a list.
        minimum = schema.min_items.get(key, 0)
        if minimum and len(entry[key]) < minimum:
            count = len(entry[key])
            problems.append(
                f"key {key!r} is an empty list; there is nothing to check"
                if count == 0
                else f"key {key!r} has {count} item{'s' if count != 1 else ''}; "
                f"at least {minimum} are needed, or there is nothing to check"
            )
        if key in schema.items:
            for index, item in enumerate(entry[key]):
                problems.extend(_item_problems(item, schema.items[key], f"{key}[{index}]"))
    if key_problem:
        problems.append(f"allowed keys for {label}: {', '.join(allowed)}")
    return problems


def _item_problems(item: Any, kind: Any, label: str) -> list[str]:
    """Validate one entry of a list-valued key; ``label`` is e.g. ``rules[0]``."""

    if kind == _SUB_CHECK:
        error = validate_check(item)
        if error is None:
            return []
        name = item.get("id") if isinstance(item, dict) else None
        return [f"{label} ({name!r}): {error}" if name is not None else f"{label}: {error}"]
    if kind == _DFM_RULE:
        if not isinstance(item, dict):
            return [f"{label} must be a mapping; got {item!r}"]
        name = item.get("rule")
        if not isinstance(name, str) or name not in RULES:
            # dfm reports a missing or unknown rule name while the known rules
            # in the same check still run; the keys of such an entry cannot be
            # judged without knowing the rule.
            return []
        rule_schema = _Schema(required={"rule": "string"}, optional={**_RULE_BASE, **_RULE_EXTRA.get(name, {})})
        return [f"{label}: {problem}" for problem in _schema_problems(item, rule_schema, f"rule {name!r}")]
    if isinstance(kind, _Schema):
        if not isinstance(item, dict):
            return [f"{label} must be a mapping; got {item!r}"]
        return [f"{label}: {problem}" for problem in _schema_problems(item, kind, "a feature selector")]
    problem = _kind_problem(label, item, kind) or _untyped_problem(label, item, kind)
    return [problem] if problem else []


def _unknown_type_error(check_type: Any) -> str:
    """Name an unrouted ``type``, suggest a close known one, list the known ones."""

    known = f"known types: {', '.join(KNOWN_CHECK_TYPES)}"
    if check_type in _UNIMPLEMENTED_TYPES:
        return f"check type {check_type!r} is specified but not implemented; {known}"
    close = []
    if isinstance(check_type, str):
        close = difflib.get_close_matches(check_type, KNOWN_CHECK_TYPES, n=1, cutoff=0.6)
    hint = f" (did you mean {close[0]!r}?)" if close else ""
    return f"unknown check type {check_type!r}{hint}; {known}"


def validate_check(check: Any) -> str | None:
    """Validate one requirement entry against ``_CHECK_SCHEMAS`` (ADR 0060).

    Returns ``None`` when the entry is valid, or one error string naming every
    problem. A ``type`` missing from the table is such a problem (ADR 0078),
    so the entry fails alone like any other invalid check; as a parametric
    sub-check it fails the parametric check before any set runs.
    """

    if not isinstance(check, dict):
        return f"check must be a mapping, got {type(check).__name__}: {check!r}"
    missing = [key for key in ("id", "type") if key not in check]
    if missing:
        return f"check is missing required key(s) {missing}"
    check_type = check["type"]
    # isinstance first: an unhashable type (a list) cannot be looked up.
    if not isinstance(check_type, str) or check_type not in _CHECK_SCHEMAS:
        return _unknown_type_error(check_type)
    body = {key: value for key, value in check.items() if key not in ("id", "type")}
    problems = _schema_problems(body, _CHECK_SCHEMAS[check_type], check_type)
    return "; ".join(problems) if problems else None


def _id_problems(checks: list[Any]) -> list[str]:
    """Return every check id that is repeated or is not a string or an integer (ADR 0089).

    The id names a check in ``checks.json``, in ``failed``, in a sweep
    directory, and in ``cadx compare``, which reads an integer id as its
    decimal string; so ``7`` and ``"7"`` are one id here too. An entry that
    is not a mapping or has no ``id`` is skipped: it fails alone under a
    fallback id when it is evaluated.
    """

    problems: list[str] = []
    first_use: dict[str, int] = {}
    for position, check in enumerate(checks):
        if not (isinstance(check, dict) and "id" in check):
            continue
        check_id = check["id"]
        if isinstance(check_id, int) and not isinstance(check_id, bool):
            check_id = str(check_id)
        if not isinstance(check_id, str):
            problems.append(f"checks[{position}] has an id that is not a string or an integer: {check_id!r}")
        elif check_id in first_use:
            problems.append(f"checks[{position}] repeats the id {check_id!r} of checks[{first_use[check_id]}]")
        else:
            first_use[check_id] = position
    return problems


def load_checks(requirements_path: Path) -> list[Any]:
    """Load a requirements file and return its checks (ADR 0069).

    Raises :class:`RequirementsFileError` naming the path and every problem
    when the file cannot be loaded, has a top-level key outside
    ``_REQUIREMENTS_SCHEMA``, defines no checks, or has a check id that is
    repeated or is not a string or an integer (ADR 0089). The entries are
    not otherwise judged here; each is validated in
    :func:`cadx.evaluate._evaluate_check`.
    """

    requirements = load_requirements(requirements_path)
    problems = _schema_problems(requirements, _REQUIREMENTS_SCHEMA, "a requirements file")
    checks = requirements.get("checks")
    if isinstance(checks, list):
        problems.extend(_id_problems(checks))
    if checks is None or checks == []:
        # A gate that checks nothing must never report a pass. Any other
        # non-list value is already reported as "must be a list".
        problems.append("it defines no checks")
    if problems:
        raise RequirementsFileError(f"requirements file {requirements_path}: {'; '.join(problems)}")
    return cast(list[Any], checks)
