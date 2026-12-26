# ruff: noqa: RUF001  (a transliteration table is made of look-alike letters)
"""Finding a character by a name that is not spelled exactly. Pure functions, no database."""

from collections.abc import Sequence
from difflib import get_close_matches
from itertools import islice, product

from app.modules.wow.constants import (
    NAME_MAX_SPELLINGS,
    NAME_SIMILARITY,
    SIMILAR_MAX_LENGTH,
    SIMILAR_MAX_SEARCHES,
    SIMILAR_NAMES_LIMIT,
)

# Cyrillic -> the Latin letters a player would type. Several values: any of them is likely.
_LATIN: dict[str, tuple[str, ...]] = {
    "а": ("a",), "б": ("b",), "в": ("v",), "г": ("g",), "ґ": ("g",), "д": ("d",), "е": ("e",),
    "є": ("ye",), "ё": ("yo",), "ж": ("zh",), "з": ("z",), "и": ("y", "i"), "і": ("i", "y"),
    "ї": ("yi",), "й": ("y",), "к": ("k",), "л": ("l",), "м": ("m",), "н": ("n",), "о": ("o",),
    "п": ("p",), "р": ("r",), "с": ("s",), "т": ("t",), "у": ("u",), "ф": ("f",), "х": ("h",),
    "ц": ("ts",), "ч": ("ch",), "ш": ("sh",), "щ": ("shch",), "ъ": ("",), "ы": ("y",),
    "ь": ("",), "э": ("e",), "ю": ("yu",), "я": ("ya",),
}  # fmt: skip


def spellings(names: Sequence[str]) -> list[str]:
    """Every name in lower case, followed by its Latin spellings if it has Cyrillic letters."""
    found: dict[str, None] = {}  # an ordered set
    for name in names:
        lowered = name.lower()
        found[lowered] = None
        choices = [_LATIN.get(letter, (letter,)) for letter in lowered]
        for letters in islice(product(*choices), NAME_MAX_SPELLINGS):
            found["".join(letters)] = None
    return list(found)


def matching_names(names: Sequence[str], known: Sequence[str]) -> list[str]:
    """The names of `known` (lower case) that `names` mean.

    The ones written exactly so, if there are any; else the exact transliterations; else the
    similar ones: at least NAME_SIMILARITY by difflib's ratio (one wrong letter in five passes).
    """
    wanted = spellings(names)
    for exact in ({name.lower() for name in names}, set(wanted)):
        if found := exact & set(known):
            return sorted(found)
    similar: set[str] = set()
    searched = [spelling for spelling in wanted if len(spelling) <= SIMILAR_MAX_LENGTH]
    for spelling in searched[:SIMILAR_MAX_SEARCHES]:
        similar.update(
            get_close_matches(spelling, known, n=SIMILAR_NAMES_LIMIT, cutoff=NAME_SIMILARITY)
        )
    return sorted(similar)
