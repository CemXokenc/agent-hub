"""Parsers for importing data from the old bot's text files (one-off migration helpers)."""

import re
from urllib.parse import parse_qs

from pydantic import ValidationError

from app.modules.wow.constants import CHARACTER_LINE_FIELDS
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.schemas import CharacterCreate, GuildCreate, UwfKillCreate


def parse_guild_list(text: str) -> list[GuildCreate]:
    """Parse the old `uaguildlist.txt`: one guild per line as a URL query string.

        region=eu&realm=Tarren Mill&name=Wrong Tactics Folks
        region=eu&realm=Tarren Mill&name=Some Guild&version=retail

    The `version` part is optional and defaults to retail; it is how guilds of another game
    version are listed once that version is supported.

    Blank lines and lines starting with `#` are skipped. Fails fast with the line number
    on a malformed line, so a typo is fixed immediately instead of silently dropping a guild.

    Note: this is URL-query syntax, so `+` means a space and a literal `&` would split the
    value. Neither occurs in the current list.
    """
    guilds: list[GuildCreate] = []
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip().lstrip("\ufeff")  # the old file may start with a BOM
        if not line or line.startswith("#"):
            continue
        params = parse_qs(line)
        try:
            guilds.append(
                GuildCreate(
                    region=params["region"][0],
                    realm_slug=params["realm"][0],
                    name=params["name"][0],
                    game_version=params.get("version", [DEFAULT_VERSION.value])[0],
                )
            )
        except (KeyError, IndexError, ValidationError) as error:
            raise ValueError(f"line {number}: cannot parse {line!r}") from error
    return guilds


def parse_character_list(
    text: str, *, game_version: str = DEFAULT_VERSION.value
) -> list[CharacterCreate]:
    """Parse the old `addCharacters.txt`: one character per line as `region name realm`.

        eu Summernight Tarren Mill
        eu Yleni Twisting Nether

    The first word is the region, the second is the character name (a name never contains
    spaces), and everything after it is the realm (realm names may contain spaces).
    Blank lines and lines starting with `#` are skipped. Fails fast with the line number.
    """
    characters: list[CharacterCreate] = []
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < CHARACTER_LINE_FIELDS:
            raise ValueError(f"line {number}: expected 'region name realm', got {line!r}")
        region, name, *realm_words = parts
        try:
            characters.append(
                CharacterCreate(
                    game_version=game_version,
                    region=region,
                    realm_slug=" ".join(realm_words),
                    name=name,
                )
            )
        except ValidationError as error:
            raise ValueError(f"line {number}: cannot parse {line!r}") from error
    return characters


_UWF_SEASON = re.compile(r"Season\s+(?P<number>\d+)\s*\((?P<boss>.+)\)")
# "Guild, Realm, [9/9 M,] 608 rank, 486 pulls [---> New name, New realm]"
_UWF_KILL = re.compile(
    r"(?P<name>[^,]+),\s*(?P<realm>.+?),?\s+"  # the comma after the realm is sometimes missing
    r"(?:(?P<progress>\d+/\d+\s*[A-Z]),\s*)?"
    r"(?P<rank>\d+)\s+rank,\s*(?P<pulls>\d+|-)\s+pulls"
    r"(?:\s*-+>\s*(?P<new_name>[^,]+),\s*(?P<new_realm>.+))?"
)


def parse_uwf(text: str, *, game_version: str = DEFAULT_VERSION.value) -> list[UwfKillCreate]:
    """Parse the old `uwf.txt`: an expansion line, then season lines, each followed by results.

        Midnight
        Season 1 (Midnight Falls)
        Grim, Hellscream, 9/9 M, 608 rank, 486 pulls

    Fails fast with the line number, so a typo never silently drops or distorts a result.
    """
    kills: list[UwfKillCreate] = []
    expansion: str | None = None
    season: re.Match[str] | None = None
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if found := _UWF_SEASON.fullmatch(line):
            season = found
        elif found := _UWF_KILL.fullmatch(line):
            if expansion is None or season is None:
                raise ValueError(f"line {number}: result before an expansion and a season")
            pulls = found["pulls"]
            try:
                kills.append(
                    UwfKillCreate(
                        game_version=game_version,
                        expansion=expansion,
                        season=int(season["number"]),
                        boss=season["boss"],
                        realm=found["realm"],
                        guild_name=found["name"],
                        world_rank=int(found["rank"]),
                        pulls=None if pulls == "-" else int(pulls),
                        progress=found["progress"],
                        renamed_to_name=found["new_name"],
                        renamed_to_realm=found["new_realm"],
                    )
                )
            except ValidationError as error:
                raise ValueError(f"line {number}: cannot parse {line!r}") from error
        elif "," in line or line.startswith("Season"):
            raise ValueError(f"line {number}: cannot parse {line!r}")
        else:
            expansion, season = line, None
    return kills
