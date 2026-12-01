"""Small helpers used by more than one cadx module (ADR 0067).

Each helper has exactly one definition here; modules import it rather than
keeping a private copy.
"""

from __future__ import annotations

from typing import Any


def vector_from(value: Any) -> list[float]:
    """Convert build123d vector-like values into plain JSON numbers."""

    if isinstance(value, (list, tuple)):
        return [float(value[0]), float(value[1]), float(value[2])]
    return [float(value.X), float(value.Y), float(value.Z)]
