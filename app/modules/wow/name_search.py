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
    """The names of `known` (lower case) that `names` mean. Every name is matched on its own.

    The one written exactly so, if there is one; else the exact transliterations; else the
    similar ones: at least NAME_SIMILARITY by difflib's ratio (one wrong letter in five passes).
    The searches for similar names are shared evenly by the names that need them.
    """
    everybody = set(known)
    found: set[str] = set()
    unmatched: list[list[str]] = []
    for name in dict.fromkeys(name.lower() for name in names):
        wanted = spellings([name])
        if exact := ({name} & everybody) or (set(wanted) & everybody):
            found |= exact
        else:
            # Latin spellings first: nearly every character name is Latin.
            unmatched.append([*wanted[1:], wanted[0]])
    if unmatched:
        searches = max(1, SIMILAR_MAX_SEARCHES // len(unmatched))
        for wanted in unmatched:
            searched = [spelling for spelling in wanted if len(spelling) <= SIMILAR_MAX_LENGTH]
            for spelling in searched[:searches]:
                found.update(
                    get_close_matches(
                        spelling, known, n=SIMILAR_NAMES_LIMIT, cutoff=NAME_SIMILARITY
                    )
                )
    return sorted(found)


def name_notes(asked: Sequence[str], shown: Sequence[str], *, complete: bool) -> list[str]:
    """What to tell the user about a search by name: similar names and names without a result.

    `shown` are the names of the results. `complete` means they are all the results: without
    that a name may only be cut off, so it is not reported as missing.
    """
    by_lower = {name.lower(): name for name in shown}
    exact: set[str] = set()
    similar: set[str] = set()
    missing: list[str] = []
    for name in asked:
        found = set(matching_names([name], list(by_lower)))
        if not found:
            missing.append(name)
        elif written := found & set(spellings([name])):
            exact |= written
        else:
            similar |= found
    notes = []
    if only_similar := sorted(similar - exact):
        notes.append("Similar name, not exact: " + ", ".join(by_lower[n] for n in only_similar))
    if missing and complete:
        notes.append("Not in these results: " + ", ".join(missing))
    return notes
