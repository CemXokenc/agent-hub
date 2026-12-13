"""Versions (flavors) of the game we store data for.

Today only retail has a data source. The version is part of every guild's and character's
identity (together with region, realm and name), so records of different versions can never
collide, and adding a version later does not require reshaping any table.
"""

from enum import StrEnum


class GameVersion(StrEnum):
    RETAIL = "retail"
    FOREVER = "forever"  # can be stored and tracked, not synced yet (no data source)
    # To make a version syncable: write a data-source client in app/integrations/ and list the
    # version in SYNCABLE_VERSIONS below. A brand new member also needs a migration, because
    # the database only accepts the known values (CHECK constraints).


DEFAULT_VERSION = GameVersion.RETAIL

# Versions we have a working data source for. Guilds of other versions can already be stored
# and tracked, but bulk sync skips them (instead of failing every run) until a source exists.
SYNCABLE_VERSIONS: frozenset[GameVersion] = frozenset({GameVersion.RETAIL})


class UnsupportedGameVersionError(Exception):
    """We have no data source for this game version yet."""


def ensure_syncable(game_version: str) -> None:
    if game_version not in {version.value for version in SYNCABLE_VERSIONS}:
        raise UnsupportedGameVersionError(f"No data source for game version {game_version!r} yet")
