"""Raids whose progress we track, and the difficulties of raider.io."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from app.modules.wow.regions import Region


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
    # The end of the raid's season in each region: later kills do not count.
    ends: Mapping[Region, datetime]

    def has_ended(self, region: Region, now: datetime) -> bool:
        return now >= self.ends[region]


def _ends(eu: str, us: str) -> dict[Region, datetime]:
    return {
        Region.EU: datetime.fromisoformat(eu).replace(tzinfo=UTC),
        Region.US: datetime.fromisoformat(us).replace(tzinfo=UTC),
    }


# One raid per season of the UWF history, oldest first. The LAST one is the current raid: the only
# one the worker refreshes, until its season ends. Finished raids are loaded once by
# `scripts.backfill_raid_history` and never rewritten, so manual corrections stay.
# Small and "awakened" raids have no UWF season and are left out on purpose.
# The season ends (UTC) come from raider.io `raiding/static-data`; check them when adding a raid.
# Exception: for Manaforge Omega raider.io gives the Midnight launch, but Cutting Edge ended with
# the pre-patch, at the weekly reset.
RAIDS: tuple[Raid, ...] = (
    Raid(
        "vault-of-the-incarnates",
        "Vault of the Incarnates",
        _ends("2023-05-10T04:00", "2023-05-09T15:00"),
    ),
    Raid(
        "aberrus-the-shadowed-crucible",
        "Aberrus, the Shadowed Crucible",
        _ends("2023-11-15T04:00", "2023-11-14T15:00"),
    ),
    Raid(
        "amirdrassil-the-dreams-hope",
        "Amirdrassil, the Dream's Hope",
        _ends("2024-04-24T04:00", "2024-04-23T15:00"),
    ),
    Raid(
        "nerubar-palace",
        "Nerub-ar Palace",
        _ends("2025-03-05T04:00", "2025-03-04T15:00"),
    ),
    Raid(
        "liberation-of-undermine",
        "Liberation of Undermine",
        _ends("2025-08-13T04:00", "2025-08-12T15:00"),
    ),
    Raid(
        "manaforge-omega",
        "Manaforge Omega",
        _ends("2026-01-21T04:00", "2026-01-20T15:00"),
    ),
    Raid(
        "tier-mn-1",
        "Midnight, tier 1",
        _ends("2026-08-19T04:00", "2026-08-18T15:00"),
    ),
    Raid(
        "the-venomous-abyss",
        "The Venomous Abyss",
        _ends("2027-02-24T04:00", "2027-02-23T15:00"),
    ),
)
CURRENT_RAID = RAIDS[-1]

# Season ends that were wrong when the history was first loaded. `scripts.recheck_raid_history`
# needs them to tell its own old rows from manual corrections.
PREVIOUS_ENDS: Mapping[str, Mapping[Region, datetime]] = {
    "manaforge-omega": _ends("2026-03-02T22:00", "2026-03-02T22:00"),
}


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
