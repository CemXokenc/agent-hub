"""Class specializations: raider.io's score order, the role and the range of every spec.

`CLASS_SPECS` lists the specs of a class in the order of raider.io's `spec_0 .. spec_3` scores,
so the index of a spec here is the number of its score column. This is knowledge about the game,
so it lives in one place and is used by the API (rankings, tournament) and by the bot
(choices for the user).

Whether a spec is melee or ranged is a rule of ours (it is how the tournament splits DPS).
"""

from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    TANK = "tank"
    HEALER = "healer"
    DPS = "dps"


@dataclass(frozen=True)
class Spec:
    name: str
    role: Role
    ranged: bool = False  # only meaningful for DPS specs


class UnknownClassError(ValueError):
    """There is no such class."""


class UnknownSpecError(ValueError):
    """The class has no such spec."""


_TANK, _HEALER, _DPS = Role.TANK, Role.HEALER, Role.DPS

CLASS_SPECS: dict[str, tuple[Spec, ...]] = {
    "Death Knight": (Spec("Blood", _TANK), Spec("Frost", _DPS), Spec("Unholy", _DPS)),
    "Demon Hunter": (
        Spec("Havoc", _DPS),
        Spec("Vengeance", _TANK),
        Spec("Devourer", _DPS, ranged=True),
    ),
    "Druid": (
        Spec("Balance", _DPS, ranged=True),
        Spec("Feral", _DPS),
        Spec("Guardian", _TANK),
        Spec("Restoration", _HEALER),
    ),
    "Evoker": (
        Spec("Devastation", _DPS, ranged=True),
        Spec("Preservation", _HEALER),
        Spec("Augmentation", _DPS, ranged=True),
    ),
    "Hunter": (
        Spec("Beast Mastery", _DPS, ranged=True),
        Spec("Marksmanship", _DPS, ranged=True),
        Spec("Survival", _DPS),
    ),
    "Mage": (
        Spec("Arcane", _DPS, ranged=True),
        Spec("Fire", _DPS, ranged=True),
        Spec("Frost", _DPS, ranged=True),
    ),
    "Monk": (Spec("Brewmaster", _TANK), Spec("Mistweaver", _HEALER), Spec("Windwalker", _DPS)),
    "Paladin": (Spec("Holy", _HEALER), Spec("Protection", _TANK), Spec("Retribution", _DPS)),
    "Priest": (Spec("Discipline", _HEALER), Spec("Holy", _HEALER), Spec("Shadow", _DPS, True)),
    "Rogue": (Spec("Assassination", _DPS), Spec("Outlaw", _DPS), Spec("Subtlety", _DPS)),
    "Shaman": (
        Spec("Elemental", _DPS, ranged=True),
        Spec("Enhancement", _DPS),
        Spec("Restoration", _HEALER),
    ),
    "Warlock": (
        Spec("Affliction", _DPS, ranged=True),
        Spec("Demonology", _DPS, ranged=True),
        Spec("Destruction", _DPS, ranged=True),
    ),
    "Warrior": (Spec("Arms", _DPS), Spec("Fury", _DPS), Spec("Protection", _TANK)),
}

CLASS_NAMES: tuple[str, ...] = tuple(CLASS_SPECS)


def canonical_class(class_name: str) -> str:
    """The class as we spell it (the input is compared ignoring case and edge spaces)."""
    wanted = class_name.strip().casefold()
    for name in CLASS_SPECS:
        if name.casefold() == wanted:
            return name
    raise UnknownClassError(f"unknown class {class_name!r}")


def spec_index(class_name: str, spec_name: str) -> int:
    """Number of the raider.io score column (`score_spec_N`) of this spec."""
    specs = CLASS_SPECS[canonical_class(class_name)]
    wanted = spec_name.strip().casefold()
    for index, spec in enumerate(specs):
        if spec.name.casefold() == wanted:
            return index
    raise UnknownSpecError(f"{canonical_class(class_name)} has no spec {spec_name!r}")


def dps_spec_keys(*, ranged: bool) -> list[tuple[str, str]]:
    """(class, spec) pairs, lower-cased, of the melee or of the ranged DPS specs."""
    return [
        (class_name.casefold(), spec.name.casefold())
        for class_name, specs in CLASS_SPECS.items()
        for spec in specs
        if spec.role is Role.DPS and spec.ranged is ranged
    ]
