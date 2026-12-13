"""Parsers for importing data from the old bot's text files (one-off migration helpers)."""

from urllib.parse import parse_qs

from pydantic import ValidationError

from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.schemas import CharacterCreate, GuildCreate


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
        if len(parts) < 3:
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
