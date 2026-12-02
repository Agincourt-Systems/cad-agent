"""Translucent facets composite through a facet-sized overlay, pixel-identically.

``renderer._render_shaded`` used to composite one full-canvas RGBA overlay per
translucent facet (cost: facets x canvas pixels). It now crops the overlay to
the facet's bounding box (LOG.md 2026-11-24 review, proposal 14). The output
must not change, so these tests compare it pixel for pixel with
``reference_render``, a straightforward full-canvas composite kept here as
the oracle.
"""

import math
import random
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw  # noqa: E402

from cadx import renderer  # noqa: E402
from cadx.materials import MATERIALS  # noqa: E402


def reference_render(batches, size, project=renderer._project_iso, light=None) -> Image.Image:
    """The pre-crop algorithm: one full-size overlay per translucent facet."""

    faces = []
    for batch in batches:
        for triangle in batch["triangles"]:
            faces.append(
                {
                    "points": [project(vertex) for vertex in triangle],
                    "normal": renderer._triangle_normal(triangle),
                    "centroid": tuple(sum(v[axis] for v in triangle) / 3.0 for axis in range(3)),
                    "spec": batch["spec"],
                }
            )
    image = Image.new("RGBA", size, (255, 255, 255, 255))
    all_x = [point[0] for face in faces for point in face["points"]]
    all_y = [point[1] for face in faces for point in face["points"]]
    min_x, max_x, min_y, max_y = min(all_x), max(all_x), min(all_y), max(all_y)
    margin = renderer._fit_margin(size)  # 48 px on any canvas of 192 px or more
    scale = min(
        (size[0] - margin * 2) / max(max_x - min_x, 1e-6),
        (size[1] - margin * 2) / max(max_y - min_y, 1e-6),
    )
    light = renderer._normalize(renderer.DEFAULT_LIGHT) if light is None else light
    view = getattr(project, "view", renderer._project_iso.view)
    draw = ImageDraw.Draw(image)
    for face in sorted(faces, key=lambda item: sum(point[2] for point in item["points"])):
        points_2d = [
            (margin + (point[0] - min_x) * scale, margin + (point[1] - min_y) * scale)
            for point in face["points"]
        ]
        fill, outline = renderer._shade_triangle(face["spec"], face["normal"], face["centroid"], light, view)
        alpha = int(face["spec"].get("alpha", 255))
        if alpha < 255:
            overlay = Image.new("RGBA", size, (0, 0, 0, 0))
            ImageDraw.Draw(overlay).polygon(points_2d, fill=(*fill, alpha), outline=(*outline, alpha))
            image.alpha_composite(overlay)
            draw = ImageDraw.Draw(image)
        else:
            draw.polygon(points_2d, fill=(*fill, 255), outline=(*outline, 255))
    return image.convert("RGB")


def random_scene(seed: int, count: int) -> list[dict]:
    """Opaque and glass facets at random positions, sizes and fractional coords."""

    rng = random.Random(seed)

    def triangles(n, spread, reach):
        out = []
        for _ in range(n):
            cx, cy, cz = (rng.uniform(-spread, spread) for _ in range(3))
            out.append([(cx + rng.uniform(-reach, reach), cy + rng.uniform(-reach, reach), cz + rng.uniform(-reach, reach)) for _ in range(3)])
        return out

    return [
        {"triangles": triangles(count, 40.0, 12.0), "spec": MATERIALS["steel"], "label": "body"},
        {"triangles": triangles(count, 45.0, 20.0), "spec": MATERIALS["glass"], "label": "lens"},
        # Thin slivers and facets reaching past the canvas margin exercise the
        # bbox rounding and clamping.
        {"triangles": triangles(count // 2, 60.0, 0.4), "spec": MATERIALS["glass"], "label": "sliver"},
    ]


def sphere(radius: float, rings: int, center_z: float) -> list:
    """A UV sphere. Its many thin, near-parallel facets are what exposed that
    PIL's polygon fill is not translation-invariant: drawing a facet shifted
    into a small overlay changed one interior pixel in 6 of 2304 facets."""

    def point(theta, phi):
        return (
            radius * math.sin(theta) * math.cos(phi),
            radius * math.sin(theta) * math.sin(phi),
            center_z + radius * math.cos(theta),
        )

    triangles = []
    for i in range(rings):
        t0, t1 = math.pi * i / rings, math.pi * (i + 1) / rings
        for j in range(2 * rings):
            p0, p1 = math.pi * j / rings, math.pi * (j + 1) / rings
            triangles.append([point(t0, p0), point(t1, p0), point(t1, p1)])
            triangles.append([point(t0, p0), point(t1, p1), point(t0, p1)])
    return triangles


def assert_identical(actual_path: Path, expected: Image.Image) -> None:
    # Compare bytes, not ``getbbox`` of a difference: on RGBA images
    # ``getbbox`` looks only at alpha and misses color differences.
    actual = Image.open(actual_path).convert("RGB")
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()


def test_glass_dome_matches_full_size_reference(tmp_path):
    batches = [
        {"triangles": sphere(20, 12, 0), "spec": MATERIALS["steel"], "label": "core"},
        {"triangles": sphere(30, 24, 10), "spec": MATERIALS["glass"], "label": "dome"},
    ]
    target = tmp_path / "out.png"

    renderer._render_shaded(batches, target)

    assert_identical(target, reference_render(batches, (900, 650)))


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("camera", ["iso", "top", "front"])
def test_cropped_composite_matches_full_size_reference(tmp_path, seed, camera):
    batches = random_scene(seed, 60)
    project = renderer.SHADED_CAMERAS[camera]
    target = tmp_path / "out.png"

    renderer._render_shaded(batches, target, (420, 300), project=project)

    assert_identical(target, reference_render(batches, (420, 300), project=project))


@pytest.mark.parametrize(
    "points",
    [
        [(10.3, 12.7), (40.5, 15.2), (22.9, 44.4)],  # inside
        [(-20.0, 5.5), (30.2, -8.1), (12.0, 25.0)],  # crosses the top-left corner
        [(70.0, 40.0), (130.0, 45.5), (90.0, 90.0)],  # crosses the bottom-right corner
        [(-50.0, -50.0), (-30.0, -45.0), (-40.0, -20.0)],  # entirely off the canvas
        [(25.0, 25.0), (25.4, 25.2), (25.1, 25.6)],  # sub-pixel
    ],
)
def test_composite_helper_matches_full_canvas_overlay(points):
    rng = random.Random(7)
    base = Image.new("RGBA", (80, 60))
    base.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256), 255) for _ in range(80 * 60)])
    fill, outline = (200, 225, 235, 110), (90, 101, 106, 110)

    expected = base.copy()
    overlay = Image.new("RGBA", expected.size, (0, 0, 0, 0))
    ImageDraw.Draw(overlay).polygon(points, fill=fill, outline=outline)
    expected.alpha_composite(overlay)
    actual = base.copy()
    scratch = Image.new("RGBA", base.size, (0, 0, 0, 0))
    renderer._composite_translucent(actual, scratch, points, fill, outline)

    assert actual.tobytes() == expected.tobytes()
    # The scratch overlay is reused for the next facet, so it must come back
    # fully transparent.
    assert scratch.getbbox() is None


def test_cropped_composite_matches_reference_on_a_small_canvas(tmp_path):
    """A small canvas composites the same way as the full-canvas reference.

    Before the small-canvas fix, a canvas narrower than twice the 48 px margin
    gave a negative fit scale and put facets off the edge, which exercised the
    crop-box clamp here. The fit margin now shrinks with the canvas, so the
    fit keeps every facet on it; the clamp is covered with off-canvas points
    by ``test_composite_helper_matches_full_canvas_overlay``.
    """

    glass = MATERIALS["glass"]
    batches = [
        {"triangles": [[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]], "spec": MATERIALS["steel"], "label": "a"},
        {"triangles": [[(-5.0, -5.0, 1.0), (15.0, -5.0, 1.0), (5.0, 15.0, 1.0)]], "spec": glass, "label": "b"},
    ]
    target = tmp_path / "out.png"
    renderer._render_shaded(batches, target, (97, 61))
    assert_identical(target, reference_render(batches, (97, 61)))
