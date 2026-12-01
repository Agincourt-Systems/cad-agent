"""Small helpers used by more than one cadx module (ADR 0067).

Each helper has exactly one definition here; modules import it rather than
keeping a private copy.
"""

from __future__ import annotations

from math import sqrt
from pathlib import Path
from typing import Any


def vector_from(value: Any) -> list[float]:
    """Convert build123d vector-like values into plain JSON numbers."""

    if isinstance(value, (list, tuple)):
        return [float(value[0]), float(value[1]), float(value[2])]
    return [float(value.X), float(value.Y), float(value.Z)]


def resolve_export_path(run_dir: Path, export_path: str) -> Path:
    """Resolve an export path recorded in ``diagnostics.json`` from this process.

    Older diagnostics may contain paths relative to the directory ``cadx run``
    was started in, such as ``artifacts/runs/0001/box.step``, while later
    commands are often given an absolute run directory. Returns the recorded
    path when it exists or is absolute; otherwise the file of the same name in
    ``run_dir``. Never raises and does not check that the result exists.
    """

    path = Path(export_path)
    if path.exists():
        return path
    if path.is_absolute():
        return path
    return run_dir / path.name


def object_index(spatial: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index the objects of a ``spatial.json`` payload by ``label``.

    Requirement target paths and DFM rules name objects by label. A later
    object with a repeated label replaces the earlier one.
    """

    return {obj["label"]: obj for obj in spatial.get("objects", [])}


def point_segment_distance(point: list[float], start: list[float], end: list[float]) -> float:
    """Shortest distance from a 2D point to a 2D line segment, in model units.

    Only the first two components of each argument are read. A zero-length
    segment is treated as the point ``start``.
    """

    px, py = point[0], point[1]
    ax, ay = start[0], start[1]
    bx, by = end[0], end[1]
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return sqrt((px - ax) ** 2 + (py - ay) ** 2)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    cx, cy = ax + t * dx, ay + t * dy
    return sqrt((px - cx) ** 2 + (py - cy) ** 2)
