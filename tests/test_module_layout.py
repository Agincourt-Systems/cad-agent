"""ADR 0067: importing any cadx submodule leaves the public authoring API intact.

A submodule import binds the submodule as an attribute of the package. When a
submodule shares a name with a function re-exported from ``cadx/__init__.py``
(the old ``cadx/publish.py``), the import replaces that function, and
``from cadx import publish`` in a design returns a module. These tests import
every submodule first, so the result does not depend on test order.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil

import cadx
import cadx.registry


def _import_every_submodule() -> list[str]:
    names = [info.name for info in pkgutil.iter_modules(cadx.__path__)]
    for name in names:
        importlib.import_module(f"cadx.{name}")
    return names


def test_public_api_survives_every_submodule_import():
    imported = _import_every_submodule()
    assert imported, "cadx has submodules to import"

    for name in cadx.__all__:
        value = getattr(cadx, name)
        assert inspect.isfunction(value), f"cadx.{name} is {value!r} after submodule imports"
        assert value is getattr(cadx.registry, name)


def test_design_import_of_publish_still_publishes_after_export_module_import():
    _import_every_submodule()

    namespace: dict = {}
    exec("from cadx import publish", namespace)
    publish = namespace["publish"]
    assert publish is cadx.registry.publish

    cadx.registry.clear_registry()
    try:
        publish("plate", {"bbox": {"min": [0, 0, 0], "max": [10, 5, 2]}})
        labels = [entry["label"] for entry in cadx.registry.snapshot_registry()["published"]]
        assert labels == ["plate"]
    finally:
        cadx.registry.clear_registry()
