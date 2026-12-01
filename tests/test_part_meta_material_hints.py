"""BOM material strings resolve to appearance presets by whole words.

``materials.material_for_part_meta`` used to match substrings, so a filled
polymer or fiberglass rendered as translucent glass and short hints fired
inside unrelated words. These tests pin the word-token behavior (LOG.md
2026-11-24 review, proposal 15).
"""

import pytest

from cadx.materials import MATERIALS, material_for_part_meta


@pytest.mark.parametrize(
    ("material", "preset"),
    [
        # Existing correct cases keep their result.
        ("stainless steel", "stainless_steel"),
        ("304 Stainless Steel", "stainless_steel"),
        ("6061 aluminum", "aluminum"),
        ("6061-T6 Aluminum", "aluminum"),
        ("Aluminium 5052", "aluminum"),
        ("Steel, mild", "steel"),
        ("carbon fiber sheet 2mm", "carbon_fiber"),
        ("glass", "glass"),
        ("Tempered Glass", "glass"),
        ("acrylic", "glass"),
        ("cast acrylic sheet", "glass"),
        ("PLA", "plastic_white"),
        ("ABS plastic", "plastic_black"),
        ("gold plated contact", "gold"),
        ("nylon 6/6", "plastic_white"),
    ],
)
def test_known_materials_keep_their_presets(material, preset):
    assert material_for_part_meta(material) == preset


@pytest.mark.parametrize(
    ("material", "preset"),
    [
        ("glass-filled nylon", "plastic_white"),
        ("glass filled nylon", "plastic_white"),
        ("GF30 nylon", "plastic_white"),
        ("Nylon PA6 GF30", "plastic_white"),
        ("carbon fiber reinforced nylon", "plastic_white"),
        ("glass-filled ABS", "plastic_black"),
    ],
)
def test_filled_polymer_resolves_to_its_base_polymer(material, preset):
    assert material_for_part_meta(material) == preset


def test_filler_marker_without_base_polymer_uses_ordinary_hints():
    # No fillable polymer named, so "carbon" is the material itself.
    assert material_for_part_meta("carbon fiber reinforced epoxy") == "carbon_fiber"


@pytest.mark.parametrize("material", ["fiberglass", "Fibreglass panel", "fiberglass sheet 3mm"])
def test_fiberglass_is_not_translucent_glass(material):
    preset = material_for_part_meta(material)
    assert preset != "glass"
    assert preset is None or int(MATERIALS[preset].get("alpha", 255)) == 255


@pytest.mark.parametrize(
    "material",
    ["steel plate", "platinum", "shock absorber foam", "golden oak", "FR4", "", "PETG"],
)
def test_short_hints_do_not_match_inside_other_words(material):
    # "plate"/"platinum" must not hit "pla", "absorber" must not hit "abs",
    # "golden" must not hit "gold". "steel plate" still resolves to steel.
    expected = {"steel plate": "steel"}.get(material)
    assert material_for_part_meta(material) == expected


def test_non_string_material_has_no_hint():
    assert material_for_part_meta(None) is None
    assert material_for_part_meta(42) is None


@pytest.mark.parametrize("material", ["glass-filled polycarbonate", "PC GF20 polycarbonate", "carbon filled polycarbonate"])
def test_filled_polycarbonate_is_not_rendered_as_translucent_glass(material):
    # Unfilled polycarbonate is clear, so its hint is the "glass" preset. A
    # filler makes it opaque, and no opaque preset is implied by the name.
    assert material_for_part_meta(material) is None
    assert material_for_part_meta("polycarbonate") == "glass"
