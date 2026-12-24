"""The class, spec and role filters of /rank: which scores compete for every class.

Pure: no database. Several values of one filter mean "any of them"; the filters narrow each
other (classes, then specs, then roles). Specs are chosen per class: a class without a chosen
spec takes part with all its specs.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.constants import ROLE_ALL
from app.modules.wow.specs import (
    CLASS_NAMES,
    CLASS_SPECS,
    Role,
    canonical_class,
    spec_index,
)

SPEC_SEPARATOR = ":"  # "Warrior:Arms"


class RankFilterError(ValueError):
    """The combination of filters makes no sense."""


@dataclass(frozen=True)
class RankFilter:
    """The chosen values in their canonical spelling and order, without repeats."""

    class_names: tuple[str, ...] = ()
    specs: tuple[tuple[str, str], ...] = ()  # (class, spec)
    roles: tuple[Role, ...] = ()  # empty: any role

    def score_columns(self) -> dict[str | None, tuple[str, ...]]:
        """class -> names of the score columns; the best of them is the score of a character.

        The key None stands for every class. A class that cannot match (none of its specs has a
        chosen role) is left out, so an empty dict means that nobody matches.
        """
        role_columns = tuple(f"score_{role.value}" for role in self.roles)
        if not self.class_names:
            return {None: role_columns or ("score_all",)}
        columns: dict[str | None, tuple[str, ...]] = {}
        for class_name in self.class_names:
            chosen = [spec for owner, spec in self.specs if owner == class_name]
            if chosen:
                found = tuple(
                    f"score_spec_{spec_index(class_name, name)}"
                    for name in chosen
                    if not self.roles or _role_of(class_name, name) in self.roles
                )
            elif self.roles:
                owned = {spec.role for spec in CLASS_SPECS[class_name]}
                found = tuple(f"score_{role.value}" for role in self.roles if role in owned)
            else:
                found = ("score_all",)
            if found:
                columns[class_name] = found
        return columns


def _role_of(class_name: str, spec_name: str) -> Role:
    return CLASS_SPECS[class_name][spec_index(class_name, spec_name)].role


def parse_rank_filter(
    class_names: Sequence[str] = (),
    specs: Sequence[str] = (),
    roles: Sequence[str] = (),
) -> RankFilter:
    """Check the values as they arrive from a request.

    A spec is written "Class:Spec"; the bare name is enough when exactly one class is chosen.
    The role "all" means no role filter.

    Raises UnknownClassError, UnknownSpecError or RankFilterError.
    """
    classes = {canonical_class(name) for name in class_names}

    chosen: set[tuple[str, int]] = set()
    for text in specs:
        class_text, separator, spec_text = text.rpartition(SPEC_SEPARATOR)
        if separator:
            owner = canonical_class(class_text)
            if owner not in classes:
                raise RankFilterError(f"Choose the class {owner} to filter by its spec")
        elif len(classes) == 1:
            owner = next(iter(classes))
        elif classes:
            raise RankFilterError(f"Write the spec with its class: Class{SPEC_SEPARATOR}{text}")
        else:
            raise RankFilterError("A spec needs a class")
        chosen.add((owner, spec_index(owner, spec_text)))

    wanted_roles: set[Role] = set()
    for text in roles:
        if text == ROLE_ALL:
            continue
        try:
            wanted_roles.add(Role(text))
        except ValueError:
            raise RankFilterError(f"Unknown role {text!r}") from None

    ordered_classes = tuple(name for name in CLASS_NAMES if name in classes)
    return RankFilter(
        class_names=ordered_classes,
        specs=tuple(
            (name, spec.name)
            for name in ordered_classes
            for index, spec in enumerate(CLASS_SPECS[name])
            if (name, index) in chosen
        ),
        roles=tuple(role for role in Role if role in wanted_roles),
    )
