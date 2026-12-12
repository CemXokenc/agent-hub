"""Versions (flavors) of the game we store data for.

Today only retail is supported. The version is part of every guild's and character's
identity (together with region, realm and name), so records of different versions can never
collide, and adding a version later does not require reshaping any table.
"""

from enum import StrEnum


class GameVersion(StrEnum):
    RETAIL = "retail"
    # To add another version of the game (e.g. "forever"), do three things:
    #   1. add a member here, e.g.  FOREVER = "forever"
    #   2. write a data-source client for it in app/integrations/
    #   3. list it in SYNCABLE_VERSIONS below once that client works.
    # Tables, API, importer and CLI scripts already carry `game_version` and need no changes.


DEFAULT_VERSION = GameVersion.RETAIL

# Versions we have a working data source for. Guilds of other versions can already be stored
# and tracked, but bulk sync skips them (instead of failing every run) until a source exists.
SYNCABLE_VERSIONS: frozenset[GameVersion] = frozenset({GameVersion.RETAIL})


class UnsupportedGameVersionError(Exception):
    """We have no data source for this game version yet."""


def ensure_syncable(game_version: str) -> None:
    if game_version not in {version.value for version in SYNCABLE_VERSIONS}:
        raise UnsupportedGameVersionError(f"No data source for game version {game_version!r} yet")
