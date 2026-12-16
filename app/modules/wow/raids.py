"""Raids whose progress we track, and the difficulties of raider.io."""

import re
from dataclasses import dataclass
from enum import StrEnum


class RaidDifficulty(StrEnum):
    NORMAL = "normal"
    HEROIC = "heroic"
    MYTHIC = "mythic"


# raider.io writes progress as a summary such as "3/9 H".
DIFFICULTY_OF_LETTER = {
    "N": RaidDifficulty.NORMAL,
    "H": RaidDifficulty.HEROIC,
    "M": RaidDifficulty.MYTHIC,
}
LETTER_OF_DIFFICULTY = {difficulty: letter for letter, difficulty in DIFFICULTY_OF_LETTER.items()}

# The order of the ranking: a mythic kill beats any number of heroic ones.
DIFFICULTY_RANK = {RaidDifficulty.MYTHIC: 0, RaidDifficulty.HEROIC: 1, RaidDifficulty.NORMAL: 2}

_SUMMARY = re.compile(r"^(\d+)/(\d+)\s+([NHM])$")


@dataclass(frozen=True)
class Raid:
    slug: str  # raider.io's name of the raid, e.g. "tier-mn-1"
    name: str  # how it is shown to people


# The raids of the current expansion, oldest first. The LAST one is the current raid: only for
# it the pulls and the best percent are asked from raider.io (live tracking).
# Check these against raider.io when a new raid opens.
RAIDS: tuple[Raid, ...] = (
    Raid("tier-mn-1", "Midnight, tier 1"),
    Raid("the-venomous-abyss", "The Venomous Abyss"),
)
CURRENT_RAID = RAIDS[-1]


def find_raid(slug: str) -> Raid | None:
    return next((raid for raid in RAIDS if raid.slug == slug.strip().casefold()), None)


def parse_summary(summary: str) -> tuple[int, int, RaidDifficulty] | None:
    """ "3/9 H" -> (3, 9, HEROIC); None when it is not a usable progress (e.g. "0/0 N")."""
    match = _SUMMARY.match(summary.strip())
    if match is None:
        return None
    killed, total = int(match[1]), int(match[2])
    if total == 0 or killed > total:
        return None
    return killed, total, DIFFICULTY_OF_LETTER[match[3]]


def summarize_attempts(
    percents: list[float | None], *, all_killed: bool
) -> tuple[int | None, float | None]:
    """(pulls, best percent of the boss) from the attempts of the boss being progressed.

    `percents` has one item per pull: the boss health left at the end (None: raider.io has no
    figure). The best percent is None when it must not be shown:
      * no pull has a figure;
      * the boss died on a pull (0% left), it is not "progress" any more;
      * all the bosses are dead, nothing is being progressed.
    """
    pulls = len(percents) or None
    known = [percent for percent in percents if percent is not None]
    if not known or all_killed or min(known) <= 0:
        return pulls, None
    return pulls, min(known)
