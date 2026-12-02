"""``placed_object`` returns an empty shape unplaced whether ``is_null`` is a
property (build123d 0.10) or a method.

build123d refuses to locate an empty shape, and an empty shape is the same at
every position, so it is returned unchanged (ADR 0081). If ``is_null`` were
read without calling it where it is a method, the bound method would never be
``True`` and the empty shape would fail as an unplaceable part.
"""

import pytest

from cadx.placement import placed_object


class _Location:
    def __init__(self, position):
        self.position = position


class _EmptyShape:
    def located(self, placement):
        raise ValueError("Cannot locate an empty shape")


class _PropertyNull(_EmptyShape):
    @property
    def is_null(self):
        return True


class _MethodNull(_EmptyShape):
    def is_null(self):
        return True


class _MethodNotNull:
    def is_null(self):
        return False

    def located(self, placement):
        return ("placed", placement)


def _entry(obj):
    return {"label": "empty", "object": obj, "placement": _Location([0, 0, 5])}


@pytest.mark.parametrize("shape_type", [_PropertyNull, _MethodNull], ids=["property", "method"])
def test_an_empty_shape_is_returned_unplaced(shape_type):
    shape = shape_type()
    assert placed_object(_entry(shape)) is shape


def test_a_method_reporting_not_null_lets_the_shape_be_located():
    entry = _entry(_MethodNotNull())
    assert placed_object(entry) == ("placed", entry["placement"])


@pytest.mark.kernel
def test_a_real_empty_part_is_returned_unplaced():
    from build123d import Box, Location, Part

    empty = Part()
    assert placed_object({"label": "empty", "object": empty, "placement": Location((0, 0, 5))}) is empty
    box = Box(1, 1, 1)
    placed = placed_object({"label": "box", "object": box, "placement": Location((0, 0, 5))})
    assert placed.bounding_box().min.Z == pytest.approx(4.5)
