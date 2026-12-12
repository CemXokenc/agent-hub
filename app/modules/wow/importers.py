"""Parsers for importing data from the old bot's text files (one-off migration helpers)."""

from urllib.parse import parse_qs

from pydantic import ValidationError

from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.schemas import GuildCreate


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
