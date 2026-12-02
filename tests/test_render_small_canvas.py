"""A shaded render on a small canvas is a correct small image.

``renderer._render_shaded`` fitted the drawing inside a fixed 48 px margin.
On a canvas under 96 px in either dimension the margin exceeded the canvas,
the fit scale went negative, and the image came out mirrored and mostly off
the canvas. Kernel-free: the triangles are given directly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")

from PIL import Image  # noqa: E402

from cadx.renderer import _render_shaded  # noqa: E402

# A right triangle whose right angle is at the projection's minimum x and
# minimum y (screen top-left), so a mirrored drawing is easy to detect.
_TRIANGLE = [[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]]


def _flat(point):
    return (point[0], point[1], point[2])


def _ink(path: Path) -> list[tuple[int, int]]:
    image = Image.open(path).convert("RGB")
    return [
        (x, y) for y in range(image.height) for x in range(image.width) if image.getpixel((x, y)) != (255, 255, 255)
    ]


def _render(tmp_path: Path, size: tuple[int, int]) -> list[tuple[int, int]]:
    target = tmp_path / f"shot_{size[0]}x{size[1]}.png"
    _render_shaded([{"triangles": _TRIANGLE, "spec": {"color": (60, 110, 160)}, "label": None}], target, size=size, project=_flat)
    with Image.open(target) as image:
        assert image.size == size
    return _ink(target)


@pytest.mark.parametrize("size", [(900, 650), (64, 64), (200, 40), (40, 200), (8, 8)], ids=str)
def test_drawing_is_inside_the_canvas_and_not_mirrored(tmp_path, size):
    ink = _render(tmp_path, size)

    assert ink, "nothing was drawn"
    xs = [x for x, _ in ink]
    ys = [y for _, y in ink]
    # The right angle is top-left: the ink's centroid lies on the top-left
    # side of its own bounding box's diagonal.
    centre_x, centre_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    assert (mean_x - centre_x) + (mean_y - centre_y) < 0
    # The fit uses most of the smaller side: at least half of it.
    assert max(max(xs) - min(xs), max(ys) - min(ys)) >= min(size) / 2


@pytest.mark.parametrize("size", [(0, 64), (64, 0), (-5, 64)], ids=str)
def test_a_canvas_without_pixels_is_rejected_by_name(tmp_path, size):
    target = tmp_path / "shot.png"

    with pytest.raises(ValueError, match="canvas size"):
        _render_shaded([{"triangles": _TRIANGLE, "spec": {"color": (60, 110, 160)}, "label": None}], target, size=size, project=_flat)
    assert not target.exists()
