"""Mass properties, inertia tensors, and material density for published parts.

ADRs 0015 (center of mass), 0035 (material density), 0037 (tensor semantics),
0045 (unresolved-material warnings), and 0047 (link-frame inertia). Split out
of ``runner.py`` by ADR 0067.
"""

from __future__ import annotations

from typing import Any

from cadx.density import resolve_density
from cadx.placement import placement_rotation
from cadx.shared import vector_from


def _rotate_inertia_to_body(tensor: list[list[float]], rotation: list[list[float]] | None) -> list[list[float]]:
    """Rotate a world-axes inertia tensor into the link (body) frame: ``Rᵀ·I·R``.

    ``matrix_of_inertia`` is computed on the *placed* object, so it equals
    ``R·I_body·Rᵀ`` (about the centroid, where a pure rotation ``R`` acts).
    Inverting that rotation with ``Rᵀ·I·R`` recovers the body-frame tensor, whose
    pose-induced off-diagonals vanish and which is translation-invariant (both
    tensors are about the centroid). With ``rotation is None`` (identity
    placement) the result equals the input exactly.
    """

    if rotation is None:
        return [row[:] for row in tensor]
    transposed = [[rotation[j][i] for j in range(3)] for i in range(3)]  # Rᵀ

    def _matmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]

    return _matmul(_matmul(transposed, tensor), rotation)



def mass_properties(obj: Any, placement: Any = None) -> dict[str, Any]:
    """Compute JSON-safe mass properties for a real build123d solid.

    ``volume`` and ``area`` are always attempted; ``center_of_mass`` and
    ``matrix_of_inertia`` (both from build123d, the latter a property about the
    part centroid in model units) are added when available. Each addition is
    guarded so a shape that cannot produce one — or a kernel-free environment —
    simply omits the key rather than failing the run.

    ``placement`` is the part's assembly placement (a build123d ``Location`` or
    ``None`` for a root); it is used only by ADR 0047 to rotate the world-axes
    inertia tensor into the link (body) frame. Defaulting it to ``None`` keeps
    the ADR 0015/0037 call signature (``mass_properties(obj)``) working.
    """

    properties: dict[str, Any] = {
        "volume": getattr(obj, "volume", None),
        "area": getattr(obj, "area", None),
    }
    try:
        from build123d import CenterOf

        properties["center_of_mass"] = vector_from(obj.center(CenterOf.MASS))
    except Exception:
        pass
    try:
        tensor = [[float(component) for component in row] for row in obj.matrix_of_inertia]
        properties["matrix_of_inertia"] = tensor
        # ADR 0037: describe the tensor so a consumer never has to infer the
        # D-007 unit trap. build123d's matrix_of_inertia is a UNIT-DENSITY
        # geometric second moment in mm^5 (density never applied), taken about
        # the part centroid, and — because ADR 0015 computes it on the *placed*
        # object — expressed in world axes at the placed pose (a rotated part
        # shows off-diagonals in world axes, not body axes). The base field stays
        # a bare 3x3 list so downstream probes that pin it are untouched; the
        # semantics ride in this sibling key, emitted together with the tensor.
        properties["matrix_of_inertia_semantics"] = {
            "units": "mm^5",
            "density": "unit (geometric)",
            "about": "part centroid",
            "axes": "world at placed pose",
        }
        # ADR 0047 (D-017): also emit the tensor rotated into the part's link
        # (body) frame (``Rᵀ·I·R``), so a URDF consumer needs no manual
        # inverse-placement rotation. Still unit-density mm^5 about the centroid;
        # only the axes differ. Emitted under the same guard as the world tensor,
        # so a consumer gets the tensor and its declared frame together or not at
        # all. The mass-scaled variant is added later by
        # ``apply_link_frame_inertia_mass`` once a density resolves.
        properties["inertia_link_frame"] = _rotate_inertia_to_body(tensor, placement_rotation(placement))
        properties["inertia_link_frame_semantics"] = {
            "units": "mm^5",
            "density": "unit (geometric)",
            "about": "part centroid",
            "axes": "link (body) frame",
        }
    except Exception:
        pass
    return properties



def apply_material_density(
    published: list[dict[str, Any]], part_meta: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Resolve a declared material to a density and a per-part mass (ADR 0035).

    Joins two facts the pipeline already carries but never combined: a material
    *name* (declared as ``publish(material=...)`` metadata, or via
    ``publish_part_meta`` and joined here by label) and a part *volume* (in
    ``mass_properties.volume``). Runs after ``_normalize_published`` — so it sees
    the finished per-object records — and before diagnostics is written, so the
    implied densities reach the ADR 0015 assembly center-of-mass weighting.

    Precedence and provenance, per object:

    * An explicit positive ``metadata.density`` always wins and is tagged
      ``density_source = "explicit"`` (author-supplied densities are never
      overwritten by a table guess).
    * Otherwise a resolvable material writes the implied density into
      ``metadata.density`` and tags ``density_source = "material:<canonical>"``.
      This is the D-008 fix: a known alloy name now *implies* density with no
      ``density=`` keyword.
    * A declared-but-unknown material guesses nothing (behaves as before) and
      records ``metadata.density_resolved = false`` so the unresolved state is a
      machine-visible fact rather than a silent gap.

    Whenever a density is resolved and a positive ``volume`` is present, writes
    ``mass_properties.mass = volume × density`` (grams). The pass mutates records
    in place and adds no keys when nothing resolves, so runs that declare no
    material stay byte-identical to before this ADR.

    ADR 0045 (deficiency D-016): the per-object ``density_resolved = false`` fact
    above is necessary but not *surfaced* — a gate that watches only the run's
    ``warnings`` channel never sees it, so a misdeclared alloy silently ships a
    massless part. This pass therefore also RETURNS a list of structured
    ``material_unresolved`` warnings — one per object that declared a material
    which did not resolve and carried no explicit density. The warning mirrors the
    ``mate_out_of_range`` record shape (``type``/``label``/``message``) and adds
    the offending ``material`` string. It is emitted from exactly that one branch,
    so the three quiet cases fall out for free: a resolving material takes the
    resolve branch, an explicit density takes the explicit branch first (even
    alongside an unknown name), and a part with no material runs neither branch.
    The caller (the worker) folds these into the run's ``warnings`` list; the run
    status is unaffected — this is a warning a consumer may choose to gate on, not
    a failure.
    """

    # Materials named through publish_part_meta live in a separate list keyed by
    # label; index them so an object without its own metadata.material can still
    # inherit one. An object's own metadata.material takes precedence.
    meta_material_by_label = {
        record["label"]: record.get("material")
        for record in part_meta
        if record.get("label") is not None
    }

    # ADR 0045: structured warnings for materials that were declared but did not
    # resolve to a density (and had no explicit density to fall back on). Returned
    # to the caller, which folds them into the run's diagnostics warnings.
    warnings: list[dict[str, Any]] = []

    for record in published:
        existing = record.get("metadata") or {}
        material = existing.get("material") or meta_material_by_label.get(record.get("label"))
        explicit = existing.get("density")

        # Decide what (if anything) to write before touching the record, so a
        # part that declares neither a material nor a density keeps its exact
        # pre-ADR shape (no empty ``metadata`` key is synthesized for it).
        density: float | None = None
        updates: dict[str, Any] = {}
        if isinstance(explicit, (int, float)) and explicit > 0:
            density = float(explicit)
            updates["density_source"] = "explicit"
        elif material is not None:
            resolved = resolve_density(material)
            if resolved is not None:
                canonical, density = resolved
                updates["density"] = density
                updates["density_source"] = f"material:{canonical}"
            else:
                # Declared but unrecognized: record the miss, never a guess, and
                # surface it as a warning so a gate watching the warnings channel
                # sees the massless part (D-016). Mirrors the mate_out_of_range
                # record shape and adds the offending material string.
                updates["density_resolved"] = False
                label = record.get("label")
                warnings.append(
                    {
                        "type": "material_unresolved",
                        "label": label,
                        "material": material,
                        "message": f"material {material!r} on {label!r} did not resolve "
                        "to a density; part has no mass",
                    }
                )

        if updates:
            record.setdefault("metadata", {}).update(updates)

        if density is not None:
            mass_properties = record.get("mass_properties")
            if isinstance(mass_properties, dict):
                volume = mass_properties.get("volume")
                if isinstance(volume, (int, float)) and volume > 0:
                    mass_properties["mass"] = float(volume) * density

    return warnings



def apply_link_frame_inertia_mass(published: list[dict[str, Any]]) -> None:
    """Emit the mass-scaled link-frame inertia tensor when a density resolved (ADR 0047).

    Runs *after* ``apply_material_density`` (which owns density resolution), so
    it can read the resolved ``metadata.density`` and the unit-density
    ``mass_properties.inertia_link_frame`` that ``mass_properties`` produced, and
    combine them:

        inertia_link_frame_mass[g·mm²] = density[g/mm³] · inertia_link_frame[mm⁵]

    Kept a separate pass (not folded into ``apply_material_density``) so the two
    concerns stay independent and a run that declares no material is byte-for-byte
    unchanged: with no resolved density this pass writes nothing, exactly as a
    density-free run already carries no ``mass``. The mate/placement geometry is
    untouched — this is purely additive per-part serialization.
    """

    for record in published:
        metadata = record.get("metadata") or {}
        density = metadata.get("density")
        mass_properties = record.get("mass_properties")
        if not isinstance(density, (int, float)) or density <= 0:
            continue
        if not isinstance(mass_properties, dict):
            continue
        link_frame = mass_properties.get("inertia_link_frame")
        if not isinstance(link_frame, list):
            continue
        mass_properties["inertia_link_frame_mass"] = [
            [float(density) * float(component) for component in row] for row in link_frame
        ]
        mass_properties["inertia_link_frame_mass_semantics"] = {
            "units": "g*mm^2",
            "density": "mass-weighted",
            "about": "part centroid",
            "axes": "link (body) frame",
            # ADR 0056 (D-033): spatial.json ships three inertia tensors; point a
            # robotics consumer at the one a URDF <inertial> wants — this
            # body-frame, mass-scaled tensor — so it does not pick the
            # world-geometric one (wrong cross-terms for a rotated part). A
            # self-describing pointer that travels with the data; docs/inertia-
            # consumers.md has the full worked recipe.
            "recommended_use": (
                "URDF <inertial>: use this tensor (body-frame, mass-scaled, "
                "g*mm^2) with the part center of mass as <origin>. See "
                "docs/inertia-consumers.md."
            ),
        }
