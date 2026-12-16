"""The (class, spec) knowledge of the game: score order, roles and the melee/ranged split."""

import pytest

from app.modules.wow.specs import (
    CLASS_NAMES,
    CLASS_SPECS,
    Role,
    UnknownClassError,
    UnknownSpecError,
    canonical_class,
    dps_spec_keys,
    spec_index,
)


def test_a_spec_is_found_by_its_position_in_raider_io_scores() -> None:
    assert spec_index("Druid", "Guardian") == 2  # the real profile used in the sync tests
    assert spec_index(" death knight ", " UNHOLY ") == 2
    assert spec_index("Warrior", "Arms") == 0


def test_unknown_input_is_rejected() -> None:
    with pytest.raises(UnknownClassError):
        canonical_class("Jedi")
    with pytest.raises(UnknownSpecError, match="Mage has no spec"):
        spec_index("Mage", "Holy")


def test_every_class_fits_raider_io_columns_and_can_be_played_by_a_role() -> None:
    assert len(CLASS_NAMES) == 13
    for class_name, specs in CLASS_SPECS.items():
        assert 2 <= len(specs) <= 4, class_name  # score_spec_0 .. score_spec_3
        assert len({spec.name for spec in specs}) == len(specs), class_name
        assert any(spec.role is Role.DPS for spec in specs), class_name


def test_melee_and_ranged_are_told_apart_by_class_and_spec() -> None:
    melee = dps_spec_keys(ranged=False)
    ranged = dps_spec_keys(ranged=True)

    # "frost" exists in two classes: a death knight is melee, a mage is ranged.
    assert ("death knight", "frost") in melee
    assert ("mage", "frost") in ranged
    assert ("mage", "frost") not in melee
    assert ("death knight", "frost") not in ranged
    assert not set(melee) & set(ranged)
    # Tanks and healers are in neither list.
    assert ("druid", "guardian") not in melee + ranged
    assert ("priest", "holy") not in melee + ranged
